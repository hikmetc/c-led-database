import { describe, expect, it } from 'vitest';
import { countSources, isThin, statedChange } from '../../src/lib/evidence';
import { fold, matchesAll, queryWords } from '../../src/lib/fold';
import { citationText, toRis, withoutDoi } from '../../src/lib/reference';
import { reportUrl } from '../../src/lib/report';
import { datasetJsonLd } from '../../src/lib/jsonld';
import { isToolEntry, publicChangelog } from '../../src/lib/server/changelog';
import { date } from '../../src/lib/format';
import { currentConcept } from '../../src/lib/site';

describe('strength of the evidence behind a share', () => {
	it('counts a source once, and says so when the data carry no source key', () => {
		expect(countSources([{ source_id: 'a' }, { source_id: 'a' }, { source_id: 'b' }, { source_id: null }])).toBe(2);
		expect(countSources([{}, {}])).toBeNull();
	});
	it('is thin below five results or with one source', () => {
		expect(isThin(4, 4)).toBe(true);
		expect(isThin(600, 1)).toBe(true);
		expect(isThin(5, 2)).toBe(false);
		expect(isThin(5, null)).toBe(false);
	});
});

describe('what a row says about its change', () => {
	const row = { pct_change: null, abs_change: null, abs_unit: null, change_in_words: false };
	it('prefers the percent, then the absolute change with its unit, then words', () => {
		expect(statedChange({ ...row, pct_change: 0 })).toEqual({ kind: 'percent', text: '0 %' });
		expect(statedChange({ ...row, abs_change: -0.09, abs_unit: 'pH' })).toMatchObject({ kind: 'absolute' });
		expect(statedChange({ ...row, abs_change: -0.09, abs_unit: 'pH' }).text).toMatch(/0\.09 pH$/);
		expect(statedChange({ ...row, change_in_words: true }).kind).toBe('words');
	});
	it('says "Not reported" only for a row that states nothing, never zero', () => {
		expect(statedChange(row)).toEqual({ kind: 'none', text: 'Not reported' });
	});
});

describe('search words', () => {
	it('folds British and American spelling', () => {
		for (const [a, b] of [['Haemolysis', 'hemolysis'], ['lipaemia', 'lipemia'], ['carboxyhaemoglobin', 'Carboxyhemoglobin'], ['analyser', 'analyzer'], ['foetal', 'fetal'], ['anaesthetic', 'anesthetic'], ['oedema', 'edema'], ['Leucocytosis', 'leukocytosis'], ['bioMérieux', 'biomerieux']]) expect(fold(a), a).toBe(fold(b));
	});
	it('wants every word, each anywhere', () => {
		const texts = ['Biotin', 'Roche Elecsys', 'Cardiac troponin; TnT, cTnI'];
		expect(matchesAll(texts, queryWords('troponin biotin'))).toBe(true);
		expect(matchesAll(texts, queryWords('troponin hemolysis'))).toBe(false);
		expect(matchesAll(texts, queryWords('  '))).toBe(false);
	});
	it('a very short word must stand by itself', () => {
		expect(matchesAll(['pH 7.40'], queryWords('ph'))).toBe(true);
		expect(matchesAll(['Phosphate'], queryWords('ph'))).toBe(false);
	});
	it('keeps the brackets of a DOI', () => {
		expect(matchesAll(['10.1016/s0009-8981(99)00123-4'], queryWords('10.1016/S0009-8981(99)00123-4'))).toBe(true);
		expect(queryWords('(hemolysis), biotin.')).toEqual(['hemolysis', 'biotin']);
	});
});

describe('citations', () => {
	const printed = '10.1097/01.FTD.0000017304.67115.D4';
	it('a copied citation holds only the registered DOI', () => {
		const text = citationText({ reference: `A B. Title. Ther Drug Monit 24:637-644, 2002. DOI: ${printed}`, doi: '10.1097/00007691-200210000-00010', pmid: '1', printed: [printed] });
		expect(text).toBe('A B. Title. Ther Drug Monit 24:637-644, 2002. https://doi.org/10.1097/00007691-200210000-00010');
	});
	it('takes every way of writing a DOI out of a reference, brackets included, and nothing else', () => {
		expect(withoutDoi('J Med 2020;1:2-3. https://doi.org/10.1000/abc.1')).toBe('J Med 2020;1:2-3.');
		expect(withoutDoi('J Med 2020;1:2-3 (doi: 10.1000/abc.1).')).toBe('J Med 2020;1:2-3.');
		expect(withoutDoi('J Med 2020;1:2-3. doi:10.1016/S0009-8981(99)00123-4')).toBe('J Med 2020;1:2-3.');
		expect(withoutDoi('J Med 2020;1:2-3. DOI: not reported in the information source.')).toBe('J Med 2020;1:2-3.');
		expect(withoutDoi('J Med 2020;10.5:2-3')).toBe('J Med 2020;10.5:2-3');
		expect(withoutDoi('Olsen, S.; Elv, E. O. T. Food 2011, 59. dx.doi.org/10.1021/jf1. (c) 2011 X.')).toBe('Olsen, S.; Elv, E. O. T. Food 2011, 59. (c) 2011 X.');
		expect(withoutDoi('J, 49:2, 69-77, DOI: 10.1080/1; https://doi.org/10.1080/1.')).toBe('J, 49:2, 69-77.');
		expect(withoutDoi('p 425 (year and DOI not printed on the page)')).toBe('p 425 (year and DOI not printed on the page)');
	});
	it('without a DOI the reference is left as it is', () => {
		expect(citationText({ reference: 'A 2001. DOI: not reported', doi: null, pmid: '77' })).toBe('A 2001. DOI: not reported PMID 77');
		expect(citationText({ reference: null, doi: null, pmid: null })).toBe('');
	});
	it('writes RIS from held fields only, the reference whole in one field', () => {
		const ris = toRis([
			{ source_id: '10.1/a', doi: '10.1000/a', pmid: '12', reference_full: 'A B. Title. J 2020. doi:10.1000/a', citation: 'B 2020', rows: 3 },
			{ source_id: 'ref:x', doi: null, pmid: null, reference_full: 'C D. Other. K 1999.', citation: null, rows: 1 }
		], (s) => `${s.rows} rows`);
		const lines = ris.split('\r\n');
		expect(lines.slice(0, 9)).toEqual(['TY  - GEN', 'TI  - A B. Title. J 2020.', 'DO  - 10.1000/a', 'UR  - https://doi.org/10.1000/a', 'AN  - 12', 'DB  - PubMed', 'N1  - 3 rows', 'ER  - ', '']);
		expect(ris.match(/^TY {2}- /gm)).toHaveLength(2);
		expect(ris).not.toMatch(/^(AU|PY|JO|T2) {2}- /m); // nothing is split out of the text
	});
});

describe('the report link', () => {
	it('fills in the row and the state of the data, and sends nothing itself', () => {
		const u = new URL(reportUrl('https://example.org/o/r/', 'tn.a b.0001', 'https://x.test/row/?id=tn.a%20b.0001', { commit: 'abcdef1234', date: '2026-01-02', rows: 1 }));
		expect(u.origin + u.pathname).toBe('https://example.org/o/r/issues/new');
		expect(u.searchParams.get('title')).toBe('Problem with evidence row tn.a b.0001');
		expect(u.searchParams.get('body')).toContain('Page: https://x.test/row/?id=tn.a%20b.0001');
		expect(u.searchParams.get('body')).toContain('commit abcdef1');
	});
});

describe('the public changelog', () => {
	const md = '# Changelog\n\n## Unreleased\n\n### Changed\n- Manager: a tool entry\n  over two lines.\n- Website: shown.\n\n### Fixed\n- Sessions: another tool entry.\n\n## 0.1.0 - 2026-01-01\n\nText.\n';
	it('leaves out entries that open with the name of a maintainer tool, and headings left empty', () => {
		const { html, hidden } = publicChangelog(md);
		expect(hidden).toBe(2);
		expect(html).toContain('Website: shown.');
		expect(html).not.toMatch(/tool entry|Fixed/);
		expect(html).toContain('0.1.0');
		expect(html).toContain('Text.');
	});
	it('goes by how an entry opens, not by a word inside it', () => {
		for (const t of ['Manager: x', 'Manager and importer: x', 'Sessions: x', 'Importer: x', 'Tools: x', '`manager/` - a desktop app', '`scripts/import_archive.py` - imports']) expect(isToolEntry(t), t).toBe(true);
		for (const t of ['Row ids: the manager records', 'Screening: criterion 17', 'Website: x', 'Management of rows']) expect(isToolEntry(t), t).toBe(false);
	});
});

describe('structured data', () => {
	const file = (path: string) => ({ path, rows: 1, bytes: 1 });
	const manifest = { row_count: 1234, data_version: { commit: 'abcdef1234', date: '2026-01-02', rows: 1234 }, files: { slim_all: file('parquet/slim_all.parquet'), slim: {}, detail: {} } } as any;
	it('describes the data set without stating what the repository does not', () => {
		const d = datasetJsonLd(manifest, { analytes: [], conceptDoi: '10.1000/z' }, 'https://x.test/b', '') as Record<string, any>;
		expect(d['@type']).toBe('Dataset');
		expect(d.dateModified).toBe('2026-01-02');
		expect(d.identifier).toBe('https://doi.org/10.1000/z');
		expect(d.distribution[0].contentUrl).toBe('https://x.test/b/data/parquet/slim_all.parquet');
		for (const k of ['license', 'creator', 'author', 'funder']) expect(d).not.toHaveProperty(k);
	});
	it('is absent where there is no public address', () => {
		expect(datasetJsonLd(manifest, { analytes: [] }, '', '')).toBeNull();
	});
});

describe('dates', () => {
	it('are written out without a time zone, and a missing one is not invented', () => {
		expect(date('2026-12-26')).toBe('26 December 2026');
		expect(date(null)).toBe('Not reported');
	});
});

describe('a concept that was merged into another one', () => {
	const renamed = { 'Old / name': 'new_name', older: 'new_name' };
	it('is found by its old name and by its old address', () => {
		expect(currentConcept('Old / name', renamed)).toBe('new_name');
		expect(currentConcept('old_name', renamed)).toBe('new_name');
		expect(currentConcept('new_name', renamed)).toBeNull();
		expect(currentConcept('older', undefined)).toBeNull();
	});
});
