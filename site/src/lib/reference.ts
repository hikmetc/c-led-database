/** Citations and the RIS export, built only from fields the database holds. */
import * as f from './format';

const DOI = String.raw`10\.\d{4,9}\/[^\s;,"'\]]*[^\s;,"'\].]`; // a full stop after it ends the sentence
const LINKED = new RegExp(String.raw`\(?\s*(?:doi\s*(?:is|=|:|\/)?\s*)?(?:(?:https?:\/\/)?(?:dx\.)?doi\.org\/|doi:\s*)?${DOI}`, 'gi');
const MISSING = /(?<=^|[.;,(]\s*)doi:?\s*(?:is\s*)?not (?:reported|printed)(?: in the information source)?\s*\.?/gi;

const GONE = '\u0000'; // stands where a DOI was taken out, so that only its own punctuation is tidied

/** A DOI may hold brackets; one that closes a bracket opened before the DOI is not part of it. */
function takeOut(hit: string): string {
	const opened = hit.startsWith('(');
	const body = opened ? hit.slice(1) : hit;
	const open = (body.match(/\(/g) ?? []).length;
	const close = (body.match(/\)/g) ?? []).length;
	// a bracket goes only together with its partner: "(doi: ...)" goes whole, "(see doi: ...)" keeps both
	if (opened) return close > open ? GONE : `(${GONE}`;
	return close > open ? `${GONE})` : GONE;
}

/**
 * A reference text without the DOIs printed in it, for use beside the registered DOI. The text
 * itself is not edited anywhere else: the row view shows it as the source prints it.
 */
export function withoutDoi(text: string, printed: (string | null | undefined)[] = []): string {
	let t = text.replace(/\s+/g, ' ').trim();
	for (const p of printed) if (p && /^10\.\d{4,9}\//.test(p.trim())) t = t.split(p.trim()).join('10.0000/removed');
	return t
		.replace(LINKED, takeOut)
		.replace(MISSING, GONE)
		.replace(/\(\s*\u0000\s*\)/g, GONE)
		.replace(/\u0000(?:[\s,;.]*\u0000)+/g, GONE)
		.replace(/(.?)([\s,;:]*)\u0000\s*([.,;:)]?)/g, (_, before: string, _gap: string, after: string) =>
			after === ')' ? `${before})` : before === '(' ? '(' : before === '.' || !after || after === ',' || after === ';' || after === ':' ? `${before} ` : `${before}${after} `
		)
		.replace(/\s+/g, ' ')
		.trim();
}

export interface SourceRecord {
	source_id: string;
	doi: string | null;
	pmid: string | null;
	reference_full: string | null;
	citation: string | null;
	rows: number;
}

/** One citation as text: the reference as recorded, with only the registered identifier. */
export function citationText(s: { reference: string | null; doi: string | null; pmid: string | null; printed?: (string | null | undefined)[] }): string {
	const parts: string[] = [];
	if (s.reference) parts.push(s.doi ? withoutDoi(s.reference, s.printed) : s.reference.trim());
	if (s.doi) parts.push(f.doiUrl(s.doi));
	else if (s.pmid) parts.push(`PMID ${s.pmid}`);
	return parts.join(' ');
}

const line = (tag: string, v: string) => `${tag}  - ${v.replace(/\s+/g, ' ').trim()}`;
/**
 * RIS records. The database holds a reference as one text, not as authors, title and year, so
 * the whole text stands in one field (TI, the field reference managers list an entry by) and
 * nothing is split or guessed; the DOI lets the reference manager complete the record.
 */
export function toRis(sources: SourceRecord[], note: (s: SourceRecord) => string): string {
	const out: string[] = [];
	for (const s of sources) {
		const text = s.reference_full ?? s.citation;
		out.push('TY  - GEN');
		if (text) out.push(line('TI', s.doi ? withoutDoi(text) || text : text));
		if (s.doi) out.push(line('DO', s.doi), line('UR', f.doiUrl(s.doi)));
		if (s.pmid) {
			out.push(line('AN', s.pmid), line('DB', 'PubMed'));
			if (!s.doi) out.push(line('UR', f.pmidUrl(s.pmid)));
		}
		out.push(line('N1', note(s)), 'ER  - ', '');
	}
	return out.join('\r\n');
}
