/** Instant typeahead over analytes, interferents and concepts (a few hundred records). */
import type { SiteIndex } from './site';
import { conceptPath } from './conceptpath.js';
import { fold, hasWord, queryWords } from './fold';

export interface Suggestion {
	id: string;
	kind: 'Analyte' | 'Interferent' | 'Concept';
	title: string;
	subtitle: string;
	href: string;
}

export function searchDocuments(index: SiteIndex): (Suggestion & { text: string; analyte: string })[] {
	const docs: (Suggestion & { text: string; analyte: string })[] = [];
	for (const a of index.analytes)
		docs.push({
			id: `a:${a.analyte_id}`, kind: 'Analyte', title: a.component, subtitle: a.system,
			href: `/analyte/${a.analyte_id}/`, text: `${a.synonyms} ${a.system} ${a.analyte_id}`, analyte: ''
		});
	for (const c of index.concepts)
		docs.push({
			id: `c:${c.concept}`, kind: 'Concept', title: c.label,
			subtitle: `${c.byAnalyte.size} ${c.byAnalyte.size === 1 ? 'analyte' : 'analytes'}`,
			href: `/concept/${conceptPath(c.concept)}/`, text: c.concept.replace(/_/g, ' '), analyte: ''
		});
	for (const i of index.interferentById.values())
		docs.push({
			id: `i:${i.interferent_id}`, kind: 'Interferent', title: i.interferent_canonical,
			subtitle: index.analyteById.get(i.analyte_id)?.component ?? '',
			href: `/interferent/${i.interferent_id}/`, text: `${i.concept.replace(/_/g, ' ')} ${i.interferent_key.replace(/_/g, ' ')}`,
			analyte: index.analyteById.get(i.analyte_id)?.synonyms ?? ''
		});
	return docs;
}

type Searcher = (q: string, limit?: number) => Suggestion[];
let cache: { index: SiteIndex; searcher: Promise<Searcher> } | null = null;

export function getSearcher(index: SiteIndex): Promise<Searcher> {
	if (cache?.index === index) return cache.searcher;
	const searcher = import('minisearch').then(({ default: MiniSearch }) => {
		const docs = searchDocuments(index);
		const byId = new Map(docs.map((d) => [d.id, d]));
		const mini = new MiniSearch({ fields: ['title', 'text', 'subtitle', 'analyte'], storeFields: [], processTerm: (t: string) => fold(t) || null });
		mini.addAll(docs);
		const rank = { Analyte: 0, Concept: 1, Interferent: 2 } as const;
		return (q: string, limit = 50) => {
			const hits = mini.search(q, { prefix: true, fuzzy: 0.15, boost: { title: 3, text: 1.5, analyte: 0.4 }, combineWith: 'AND' });
			return hits
				.map((h) => ({ doc: byId.get(h.id as string)!, score: h.score }))
				.sort((a, b) => rank[a.doc.kind] - rank[b.doc.kind] || b.score - a.score)
				.slice(0, limit)
				.map(({ doc }) => ({ id: doc.id, kind: doc.kind, title: doc.title, subtitle: doc.subtitle, href: doc.href }));
		};
	});
	cache = { index, searcher };
	return searcher;
}

/** Split text around the words of a query, for highlighting. A word in the other spelling is marked whole. */
export function highlightParts(text: string, q: string): { text: string; hit: boolean }[] {
	const words = queryWords(q).filter((w) => w.length > 1);
	if (!words.length || !text) return [{ text, hit: false }];
	const raw = q.trim().split(/\s+/).filter((w) => w.length > 1).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
	const literal = new RegExp(`(${raw.join('|')})`, 'gi');
	const out: { text: string; hit: boolean }[] = [];
	for (const token of text.split(/(\s+)/)) {
		if (!token) continue;
		const pieces = token.split(literal);
		if (pieces.length > 1 && words.some((w) => hasWord(fold(token), w))) out.push(...pieces.map((p, i) => ({ text: p, hit: i % 2 === 1 })));
		else out.push({ text: token, hit: words.some((w) => hasWord(fold(token), w)) });
	}
	// neighbouring pieces of the same kind are one
	const merged: typeof out = [];
	for (const p of out) {
		const last = merged[merged.length - 1];
		if (!p.text) continue;
		if (last && last.hit === p.hit) last.text += p.text;
		else merged.push({ ...p });
	}
	return merged;
}
