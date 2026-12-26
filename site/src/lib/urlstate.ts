/** Filter and view state kept in the URL so every view can be shared. */
export const FILTER_KEYS = ['interferent', 'concept', 'variant', 'platform', 'analyzer', 'sample', 'direction', 'realistic', 'design', 'clinical', 'realworld', 'ref', 'note'] as const;
/** The four fields of the study appraisal, shown as one menu. */
export const APPRAISAL_KEYS = ['realistic', 'design', 'clinical', 'realworld'] as const satisfies readonly FilterKey[];
export type FilterKey = (typeof FILTER_KEYS)[number];
export type Filters = Record<FilterKey, string[]>;

export interface ViewState {
	/** null = the analyte's default APS (or, for an absolute APS, none entered yet) */
	aps: number | null;
	/** null = the kind of the analyte's default APS; otherwise the kind the reader chose */
	apsKind: 'absolute' | 'percent' | null;
	apsUnit: string | null;
	scale: 'symlog' | 'linear';
	filters: Filters;
}

export function emptyFilters(): Filters {
	return Object.fromEntries(FILTER_KEYS.map((k) => [k, [] as string[]])) as Filters;
}

export function defaultState(): ViewState {
	return { aps: null, apsKind: null, apsUnit: null, scale: 'symlog', filters: emptyFilters() };
}

export function decodeState(params: URLSearchParams): ViewState {
	const state = defaultState();
	const aps = params.get('aps');
	if (aps !== null && aps.trim() !== '') {
		const n = Number(aps);
		if (Number.isFinite(n) && n > 0) state.aps = n;
	}
	const kind = params.get('apsin');
	if (kind === 'pct') state.apsKind = 'percent';
	if (kind === 'abs') state.apsKind = 'absolute';
	// a unit goes with an absolute APS: one chosen here, or the analyte's own absolute default (no apsin)
	const unit = params.get('apsunit');
	if ((kind === 'abs' || kind === null) && unit && unit.trim() !== '' && unit.length <= 24) state.apsUnit = unit;
	if (params.get('scale') === 'linear') state.scale = 'linear';
	for (const key of FILTER_KEYS) {
		state.filters[key] = [...new Set(params.getAll(key).filter((v) => v !== ''))];
	}
	return state;
}

/** Writes only what differs from the defaults; keeps unrelated parameters of `base`. */
export function encodeState(state: ViewState, base?: URLSearchParams): URLSearchParams {
	const out = new URLSearchParams(base);
	for (const key of ['aps', 'apsin', 'apsunit', 'scale', ...FILTER_KEYS]) out.delete(key);
	if (state.aps !== null) out.set('aps', String(state.aps));
	if (state.apsKind === 'percent') out.set('apsin', 'pct');
	if (state.apsKind === 'absolute') out.set('apsin', 'abs');
	if (state.apsUnit && state.apsKind !== 'percent') out.set('apsunit', state.apsUnit);
	if (state.scale === 'linear') out.set('scale', 'linear');
	for (const key of FILTER_KEYS) for (const v of state.filters[key]) out.append(key, v);
	return out;
}

export function activeFilterCount(filters: Filters): number {
	return FILTER_KEYS.reduce((n, k) => n + filters[k].length, 0);
}
