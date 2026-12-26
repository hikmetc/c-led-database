/** The questions the pages ask of the data. Each reads one Parquet file of the deploy set. */
import type { Manifest, SlimRow } from '../types';
import type { SiteIndex } from '../site';
import type { SourceRecord } from '../reference';
import { countSources } from '../evidence';
import { matchesAll, queryWords } from '../fold';
import { judgeRow, type ApsSpec, type Measured } from '$lib/aps';
import { emptyFilters, type Filters } from '../urlstate';
import { analyteIdOfRow } from '../rowid';
import { readRow, readTable, warm, type Row } from './store';
import { applyFilters, facetCounts } from './filter';

export type { FacetOption } from './filter';

function slimFile(manifest: Manifest, analyteId: string) {
	const f = manifest.files.slim[analyteId];
	if (!f) throw new Error(`Unknown analyte "${analyteId}"`);
	return f;
}
const byIds = (a: SlimRow, b: SlimRow) => (a.interferent_id < b.interferent_id ? -1 : a.interferent_id > b.interferent_id ? 1 : a.row_id < b.row_id ? -1 : a.row_id > b.row_id ? 1 : 0);

/** Begin downloading an analyte's rows before anything asks for them. */
export function warmAnalyte(manifest: Manifest, analyteId: string): void {
	const f = manifest.files.slim[analyteId];
	if (f) warm(f.path, f.bytes);
}

/** Evidence rows of one analyte (analyte page, interferent page), filtered. */
export async function analyteRows(manifest: Manifest, analyteId: string, filters: Filters, fixed: Record<string, string> = {}) {
	const f = slimFile(manifest, analyteId);
	return applyFilters(await readTable<SlimRow>(f.path, f.bytes), filters, fixed);
}

/** Every value of every facet for an analyte, with counts. */
export async function analyteFacets(manifest: Manifest, analyteId: string, fixed: Record<string, string> = {}) {
	const f = slimFile(manifest, analyteId);
	return facetCounts(applyFilters(await readTable<SlimRow>(f.path, f.bytes), emptyFilters(), fixed));
}

export interface MatrixCell {
	concept: string;
	analyte_id: string;
	n: number;
	plottable: number;
	exceeds: number;
	/** distinct sources of the numeric results; null when the data carry no source key */
	sources: number | null;
}
/** Concept x analyte: rows, plottable rows, and plottable rows beyond the default APS. */
export async function matrixCells(manifest: Manifest): Promise<MatrixCell[]> {
	const f = manifest.files.slim_all;
	const has = (c: string) => manifest.slim_columns.some((x) => x.name === c);
	const rows = await readTable<SlimRow>(f.path, f.bytes, ['concept', 'analyte_id', 'exceeds_aps', ...(has('source_id') ? ['source_id'] : [])]);
	const cells = new Map<string, MatrixCell>();
	const numeric = new Map<string, SlimRow[]>();
	for (const r of rows) {
		const key = `${r.concept}|${r.analyte_id}`;
		let c = cells.get(key);
		if (!c) cells.set(key, (c = { concept: r.concept, analyte_id: r.analyte_id, n: 0, plottable: 0, exceeds: 0, sources: null }));
		c.n += 1;
		// exceeds_aps is the build's judgement against the analyte's default APS, percent or absolute
		const e = (r as unknown as { exceeds_aps: boolean | null }).exceeds_aps;
		if (e === true || e === false) {
			c.plottable += 1;
			if (e) c.exceeds += 1;
			const list = numeric.get(key);
			if (list) list.push(r);
			else numeric.set(key, [r]);
		}
	}
	for (const [key, list] of numeric) cells.get(key)!.sources = countSources(list);
	return [...cells.values()];
}

/** One concept across all analytes. */
export async function conceptRows(manifest: Manifest, concept: string) {
	const f = manifest.files.slim_all;
	const rows = await readTable<SlimRow>(f.path, f.bytes);
	return rows.filter((r) => r.concept === concept).sort((a, b) => (a.analyte_id < b.analyte_id ? -1 : a.analyte_id > b.analyte_id ? 1 : byIds(a, b)));
}

export const SEARCH_PAGE = 25;
const SLIM_SEARCH_COLUMNS = ['interferent_canonical', 'interferent_verbatim', 'platform', 'analyzer', 'sample_type', 'measurand_variant', 'doi', 'pmid'];
const DETAIL_SEARCH_COLUMNS = ['citation', 'full_reference_from_pdf', 'reference_full_resolved'];
const ROW_ID = /^[a-z0-9]+\.\S+\.\d{4,}$/i;

export interface SearchHit extends SlimRow {
	citation?: string | null;
}
/**
 * Evidence rows in which every word of the query occurs, each word anywhere: the short text
 * columns of slim_all, the name and synonyms of the analyte, and the concept. British and American
 * spellings are the same word. A row id is not searched as text (it repeats file names); a whole
 * row id finds its row. `withCitations` also reads the citation columns of every detail file.
 */
export async function searchRows(manifest: Manifest, index: SiteIndex | null, q: string, page: number, withCitations: boolean) {
	const f = manifest.files.slim_all;
	const rows = await readTable<SlimRow>(f.path, f.bytes);
	const id = q.trim().toLowerCase();
	const exact = ROW_ID.test(id) ? rows.filter((r) => r.row_id.toLowerCase() === id) : [];
	if (exact.length) return { total: exact.length, rows: exact as SearchHit[] };

	const words = queryWords(q);
	const analyteText = new Map((index?.analytes ?? []).map((a) => [a.analyte_id, `${a.component}; ${a.synonyms}`]));
	const conceptText = new Map((index?.concepts ?? []).map((c) => [c.concept, c.label]));
	let citations: Map<string, Row> | null = null;
	if (withCitations) {
		const parts = await Promise.all(Object.values(manifest.files.detail).map((d) => readTable(d.path, d.bytes, ['row_id', ...DETAIL_SEARCH_COLUMNS])));
		citations = new Map();
		for (const part of parts) for (const r of part) citations.set(r.row_id as string, r);
	}
	const hits: SearchHit[] = [];
	for (const r of rows) {
		const extra = citations?.get(r.row_id);
		const texts = SLIM_SEARCH_COLUMNS.map((c) => (r as unknown as Row)[c] as string | null);
		texts.push(analyteText.get(r.analyte_id) ?? r.analyte_id, conceptText.get(r.concept) ?? r.concept);
		if (extra) for (const c of DETAIL_SEARCH_COLUMNS) texts.push(extra[c] as string | null);
		if (matchesAll(texts, words)) hits.push(extra ? { ...r, citation: extra.citation as string | null } : r);
	}
	const start = Math.max(0, page) * SEARCH_PAGE;
	return { total: hits.length, rows: hits.slice(start, start + SEARCH_PAGE) };
}

/** Every distinct source of the database (one small file), by its key. */
export async function sourceIndex(manifest: Manifest): Promise<Map<string, SourceRecord>> {
	const f = manifest.files.sources;
	if (!f) return new Map();
	return new Map((await readTable<SourceRecord>(f.path, f.bytes)).map((s) => [s.source_id, s]));
}

export interface RowDetail {
	detail: Record<string, string | null>;
	slim: Record<string, unknown> | null;
}
/** One evidence row: every source column from detail/<analyte>.parquet, verbatim. */
export async function rowDetail(manifest: Manifest, rowId: string): Promise<RowDetail | null> {
	const analyteId = analyteIdOfRow(rowId);
	if (!analyteId || !manifest.files.detail[analyteId]) return null;
	const d = manifest.files.detail[analyteId];
	const s = slimFile(manifest, analyteId);
	const [detail, slimRows] = await Promise.all([readRow(d.path, d.bytes, 'row_id', rowId), readTable(s.path, s.bytes)]);
	if (!detail) return null;
	return { detail: detail as Record<string, string | null>, slim: slimRows.find((r) => r.row_id === rowId) ?? null };
}

/** Source columns a reader needs beside the normalised fields; read from the detail file. */
const EXPORT_DETAIL = [
	'analyte_verbatim', 'interferent_concentration_exact_with_units', 'baseline_analyte_concentration', 'final_analyte_concentration',
	'absolute_change_as_reported', 'percentage_change_as_reported', 'absolute_change_calculated', 'percentage_change_calculated',
	'magnitude_of_change_verbatim_from_source', 'study_method_details', 'additional_sources_of_bias', 'notes', 'citation'
];

/**
 * The current selection for the CSV download: every normalised field, the concentrations, values,
 * notes and the reference as printed, the verdict at the APS in use, and on every line the state
 * of the data and the address of the page, so the file explains itself.
 */
export async function exportRows(manifest: Manifest, analyteId: string, filters: Filters, fixed: Record<string, string>, spec: ApsSpec, pageUrl: string): Promise<Row[]> {
	const f = slimFile(manifest, analyteId);
	const d = manifest.files.detail[analyteId];
	const wanted = EXPORT_DETAIL.filter((c) => manifest.detail_columns.some((x) => x.name === c));
	const [slim, detail] = await Promise.all([readTable(f.path, f.bytes), readTable(d.path, d.bytes)]);
	const byId = new Map(detail.map((r) => [r.row_id as string, r]));
	const v = manifest.data_version;
	return applyFilters(slim, filters, fixed).map((r) => {
		const more = byId.get(r.row_id as string) ?? {};
		return {
			...r,
			...Object.fromEntries(wanted.map((c) => [c, more[c] ?? null])),
			full_reference: more.reference_full_resolved ?? more.full_reference_from_pdf ?? null,
			active_aps_percent: spec.kind === 'percent' ? spec.value : null,
			active_aps_absolute: spec.kind === 'absolute' && Number.isFinite(spec.value) ? spec.value : null,
			active_aps_unit: spec.kind === 'absolute' ? spec.unit : null,
			verdict_at_active_aps: judgeRow(r as unknown as Measured, spec),
			data_date: v?.date ?? null,
			data_commit: v?.commit ?? null,
			page_url: pageUrl
		};
	});
}
