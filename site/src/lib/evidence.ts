/** How strong the evidence behind a share is, and what a row says about its change. */
import type { SlimRow } from './types';
import * as f from './format';

/** Below either of these a share says little: it is shown, but marked, and never leads a ranking. */
export const MIN_RESULTS = 5;
export const MIN_SOURCES = 2;

/** Distinct sources of some rows; null when the data carry no source key (before schema 1.3). */
export function countSources(rows: Iterable<{ source_id?: string | null }>): number | null {
	const seen = new Set<string>();
	let known = false;
	for (const r of rows) {
		if (r.source_id !== undefined) known = true;
		if (r.source_id) seen.add(r.source_id);
	}
	return known ? seen.size : null;
}

/** Thin evidence: fewer than five numeric results, or all of them from one source. */
export function isThin(results: number, sources: number | null): boolean {
	return results < MIN_RESULTS || (sources !== null && sources < MIN_SOURCES);
}
export const THIN_TEXT = `fewer than ${MIN_RESULTS} numeric results, or all from one source`;

export function sourcesText(n: number | null): string {
	return n === null ? '' : `${f.int(n)} ${n === 1 ? 'source' : 'sources'}`;
}

export const CONFLICT_SHORT = 'Direction and sign disagree';
export const CONFLICT_LONG =
	'The stated direction of effect and the sign of the recorded change contradict each other. This happens, for example, when the values before and after the interferent was removed are recorded as baseline and final. Neither is corrected here; the source has to settle it.';

type Changed = Pick<SlimRow, 'pct_change' | 'abs_change' | 'abs_unit' | 'change_in_words'>;
export const IN_WORDS = 'Stated in words, see the row';
/**
 * What a row says about its change, for a reader: the percent change; else the absolute change
 * with its unit; else that the source states it in words; and "Not reported" only for a row that
 * states nothing. A missing number is never shown as zero.
 */
export function statedChange(r: Changed): { kind: 'percent' | 'absolute' | 'words' | 'none'; text: string } {
	if (typeof r.pct_change === 'number' && Number.isFinite(r.pct_change)) return { kind: 'percent', text: f.pct(r.pct_change) };
	if (typeof r.abs_change === 'number' && Number.isFinite(r.abs_change)) return { kind: 'absolute', text: f.absChange(r.abs_change, r.abs_unit) + (r.abs_unit ? '' : ' (unit?)') };
	if (r.change_in_words) return { kind: 'words', text: IN_WORDS };
	return { kind: 'none', text: f.NOT_REPORTED };
}
