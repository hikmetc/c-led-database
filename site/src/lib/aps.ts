/**
 * APS logic. The APS is either a percentage or an absolute value in a unit, as the reader
 * chooses. A row exceeds when the absolute value of its change is greater than the APS: the
 * percent change against a percentage, the absolute change against an absolute value (and only
 * when the row reports that change in the same unit). A missing value is never zero.
 */
export type Judgement = 'exceeds' | 'within' | 'not_computable';

export const APS_MIN = 0.1;
export const APS_MAX = 1000;
export const APS_STEP = 0.1;

export function isNumber(v: unknown): v is number {
	return typeof v === 'number' && Number.isFinite(v);
}

export function judge(pctChange: number | null | undefined, aps: number): Judgement {
	if (!isNumber(pctChange) || !isNumber(aps)) return 'not_computable';
	return Math.abs(pctChange) > aps ? 'exceeds' : 'within';
}

export type ApsKind = 'percent' | 'absolute';
export interface ApsSpec {
	kind: ApsKind;
	/** NaN while an absolute APS has not been entered yet */
	value: number;
	/** the unit of an absolute APS; null for a percentage */
	unit: string | null;
}
export interface Measured {
	pct_change: number | null;
	abs_change?: number | null;
	abs_unit?: string | null;
	abs_change_std?: number | null;
	abs_unit_std?: string | null;
}

/** The absolute change of a row in the analyte's reporting unit, with that unit; the change as
 * read from the source when the data has no converted column (schema 1.1). */
export function standardChange(row: Measured): { value: number | null; unit: string | null } {
	if (row.abs_change_std !== undefined || row.abs_unit_std !== undefined)
		return isNumber(row.abs_change_std) && row.abs_unit_std ? { value: row.abs_change_std, unit: row.abs_unit_std } : { value: null, unit: null };
	return isNumber(row.abs_change) && row.abs_unit ? { value: row.abs_change, unit: row.abs_unit } : { value: null, unit: null };
}

/** The APS an analyte is judged against by default: an absolute value when its record carries one. */
export function defaultSpec(a: { aps_percent: number; aps_kind?: string; aps_absolute?: number | string | null; aps_absolute_unit?: string | null } | null | undefined): ApsSpec {
	const abs = Number(a?.aps_absolute);
	if (a && a.aps_kind === 'absolute' && a.aps_absolute !== null && a.aps_absolute !== '' && Number.isFinite(abs) && abs > 0 && a.aps_absolute_unit)
		return { kind: 'absolute', value: abs, unit: a.aps_absolute_unit };
	return { kind: 'percent', value: a?.aps_percent ?? NaN, unit: null };
}

export function sameSpec(a: ApsSpec, b: ApsSpec): boolean {
	return a.kind === b.kind && a.unit === b.unit && (a.value === b.value || (Number.isNaN(a.value) && Number.isNaN(b.value)));
}

export function percentSpec(value: number): ApsSpec {
	return { kind: 'percent', value, unit: null };
}

/** The change of a row that this kind of APS is compared with, or null when the row has none. */
export function measuredValue(row: Measured, kind: ApsKind, unit: string | null): number | null {
	if (kind === 'percent') return isNumber(row.pct_change) ? row.pct_change : null;
	const std = standardChange(row);
	return std.value !== null && !!unit && std.unit === unit ? std.value : null;
}

export function judgeValue(value: number | null | undefined, aps: number): Judgement {
	return judge(value, aps);
}

export function judgeRow(row: Measured, spec: ApsSpec): Judgement {
	return judge(measuredValue(row, spec.kind, spec.unit), spec.value);
}

export function summarizeValues(values: Iterable<number | null>, aps: number): ApsSummary {
	let n = 0;
	let exceeds = 0;
	let within = 0;
	for (const v of values) {
		n += 1;
		const j = judge(v, aps);
		if (j === 'exceeds') exceeds += 1;
		else if (j === 'within') within += 1;
	}
	const plottable = exceeds + within;
	return { rows: n, plottable, notPlottable: n - plottable, exceeds, within, share: plottable ? exceeds / plottable : null };
}

/** The units in which the rows report an absolute change, most frequent first. */
export function unitCounts(rows: Iterable<Measured>): { unit: string; n: number }[] {
	const m = new Map<string, number>();
	for (const r of rows) {
		const std = standardChange(r);
		if (std.value !== null && std.unit) m.set(std.unit, (m.get(std.unit) ?? 0) + 1);
	}
	return [...m.entries()].map(([unit, n]) => ({ unit, n })).sort((a, b) => b.n - a.n || a.unit.localeCompare(b.unit));
}

/** An absolute APS as typed: any positive number, kept to six significant digits. */
export function cleanAbsolute(v: number): number {
	return Number.isFinite(v) && v > 0 ? Number(v.toPrecision(6)) : NaN;
}

/** Snap to the 0.1 % step and keep within the allowed range. */
export function clampAps(v: number): number {
	const snapped = Math.round(v * 10) / 10;
	return Math.min(APS_MAX, Math.max(APS_MIN, snapped));
}

/** Read `?aps=` from a URL. Anything unusable falls back to the analyte's default. */
export function resolveAps(raw: string | null | undefined, defaultAps: number): { value: number; isDefault: boolean } {
	if (raw == null || raw.trim() === '') return { value: defaultAps, isDefault: true };
	const n = Number(raw);
	if (!Number.isFinite(n) || n <= 0) return { value: defaultAps, isDefault: true };
	const value = clampAps(n);
	return { value, isDefault: value === defaultAps };
}

export interface ApsSummary {
	rows: number;
	plottable: number;
	notPlottable: number;
	exceeds: number;
	within: number;
	/** share of plottable rows that exceed; null when nothing is plottable */
	share: number | null;
}

export function summarize(rows: Iterable<{ pct_change: number | null }>, aps: number): ApsSummary {
	let n = 0;
	let exceeds = 0;
	let within = 0;
	for (const r of rows) {
		n += 1;
		const j = judge(r.pct_change, aps);
		if (j === 'exceeds') exceeds += 1;
		else if (j === 'within') within += 1;
	}
	const plottable = exceeds + within;
	return { rows: n, plottable, notPlottable: n - plottable, exceeds, within, share: plottable ? exceeds / plottable : null };
}

/** Upper end of the APS slider: wide enough to cross the bulk of this analyte's effects. */
export function sliderMax(defaultAps: number, absPctChanges: number[]): number {
	const sorted = absPctChanges.filter(isNumber).sort((a, b) => a - b);
	const q75 = sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.75))] : 0;
	const target = Math.max(defaultAps * 3, q75, 5);
	const nice = [5, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200];
	return nice.find((v) => v >= target) ?? 200;
}
