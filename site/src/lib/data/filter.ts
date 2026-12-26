import { FILTER_KEYS, type FilterKey, type Filters } from '../urlstate';

/** URL filter key -> slim Parquet column. Facets use ids and normalised fields only. */
export const FILTER_COLUMNS: Record<Exclude<FilterKey, 'note'>, string> = {
	interferent: 'interferent_id',
	concept: 'concept',
	variant: 'measurand_variant',
	platform: 'platform',
	analyzer: 'analyzer',
	sample: 'sample_type',
	direction: 'direction',
	realistic: 'realistic_concentration',
	design: 'design_appropriate',
	clinical: 'clinically_significant',
	realworld: 'real_world',
	ref: 'reference_status'
};

type AnyRow = Record<string, unknown>;

/** Derived notes a row can carry; one row may carry several. */
export const NOTES: Record<string, { label: string; test: (r: AnyRow) => boolean }> = {
	sign_conflict: { label: 'Direction and sign disagree', test: (r) => r.sign_conflict === true },
	also_listed: { label: 'Possible repeat in another table', test: (r) => typeof r.also_listed_under === 'string' && r.also_listed_under !== '' },
	in_words: { label: 'Change stated in words only', test: (r) => r.change_in_words === true },
	corrected: { label: 'Identifier corrected', test: (r) => r.reference_origin === 'corrected' }
};

/** The values of a row under one filter. */
export function filterValues(key: FilterKey, row: object): string[] {
	const r = row as AnyRow;
	if (key === 'note') return Object.keys(NOTES).filter((n) => NOTES[n].test(r));
	const v = r[FILTER_COLUMNS[key]];
	return typeof v === 'string' ? [v] : [];
}

/** Rows that satisfy every active filter (values of one filter are alternatives). */
export function applyFilters<T extends object>(rows: T[], filters: Filters, fixed: Record<string, string> = {}): T[] {
	const pinned = Object.entries(fixed);
	const tests = FILTER_KEYS.filter((k) => filters[k]?.length).map((k) => [k, new Set(filters[k])] as const);
	if (!pinned.length && !tests.length) return rows;
	return rows.filter((r) => pinned.every(([col, v]) => (r as AnyRow)[col] === v) && tests.every(([k, allowed]) => filterValues(k, r).some((v) => allowed.has(v))));
}

export interface FacetOption {
	value: string;
	n: number;
}
/** Every value of every facet with its row count, most frequent first. */
export function facetCounts(rows: object[]): Record<FilterKey, FacetOption[]> {
	const out = {} as Record<FilterKey, FacetOption[]>;
	for (const key of FILTER_KEYS) {
		const counts = new Map<string, number>();
		for (const r of rows) for (const v of filterValues(key, r)) counts.set(v, (counts.get(v) ?? 0) + 1);
		out[key] = [...counts].map(([value, n]) => ({ value, n })).sort((a, b) => b.n - a.n || a.value.localeCompare(b.value));
	}
	return out;
}
