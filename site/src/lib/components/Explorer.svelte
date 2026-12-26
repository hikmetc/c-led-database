<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { base } from '$app/paths';
	import { replaceState } from '$app/navigation';
	import { getSite } from '$lib/context';
	import { currentConcept, type AnalyteView } from '$lib/site';
	import type { Interferent, SlimRow } from '$lib/types';
	import { analyteFacets, analyteRows, exportRows, warmAnalyte, type FacetOption } from '$lib/data/queries';
	import { decodeState, defaultState, encodeState, activeFilterCount, emptyFilters, APPRAISAL_KEYS, FILTER_KEYS, type FilterKey, type ViewState } from '$lib/urlstate';
	import { NOTES } from '$lib/data/filter';
	import { CONFLICT_LONG, CONFLICT_SHORT, countSources, isThin, sourcesText, THIN_TEXT } from '$lib/evidence';
	import { saveText } from '$lib/download';
	import { measuredValue, sliderMax, summarizeValues, clampAps, cleanAbsolute, unitCounts, defaultSpec, sameSpec, type ApsSpec } from '$lib/aps';
	import { quantile } from '$lib/scales';
	import { drawerRow } from '$lib/stores';
	import * as f from '$lib/format';
	import ApsControl from './ApsControl.svelte';
	import FilterMenu, { type Group as MenuGroup } from './FilterMenu.svelte';
	import ChartFrame from './ChartFrame.svelte';
	import RankedBars, { type Ranked } from './RankedBars.svelte';
	import DirectionBars, { type DirectionRow } from './DirectionBars.svelte';
	import EffectStrip, { type StripPoint } from './EffectStrip.svelte';
	import EvidenceTable from './EvidenceTable.svelte';
	import Sources from './Sources.svelte';
	import StateBlock from './StateBlock.svelte';

	let { analyte, interferent }: { analyte: AnalyteView; interferent?: Interferent } = $props();
	const site = getSite();
	const fixed = $derived(interferent ? { interferent_id: interferent.interferent_id } : ({} as Record<string, string>));
	const facetKeys = $derived(FILTER_KEYS.filter((k) => !(interferent && (k === 'interferent' || k === 'concept'))));
	const FACET_LABELS: Record<FilterKey, string> = $derived({
		interferent: 'Interferent', concept: 'Concept', variant: analyte.variant_label || 'Form', platform: 'Platform', analyzer: 'Analyzer',
		sample: 'Sample type', direction: 'Direction', realistic: 'Realistic concentration', design: 'Study design appropriate',
		clinical: 'Clinically significant', realworld: 'Real-world practice', ref: 'Reference', note: 'Notes'
	});
	/** The menus of the bar: one per filter, the four appraisal fields together in one. */
	const menus = $derived.by(() => {
		const group = (key: FilterKey): MenuGroup => ({
			key,
			label: FACET_LABELS[key],
			options: (facets[key] ?? []).map((o) => ({ value: o.value, label: labelOf(key, o.value), n: o.n })),
			selected: view.filters[key]
		});
		const appraisal: readonly FilterKey[] = APPRAISAL_KEYS;
		const out: { label: string; groups: MenuGroup[] }[] = [];
		for (const key of facetKeys) {
			if (key === 'variant' && !analyte.variant_label) continue;
			if (key === appraisal[0]) out.push({ label: 'Study appraisal', groups: appraisal.map(group) });
			else if (!appraisal.includes(key)) out.push({ label: FACET_LABELS[key], groups: [group(key)] });
		}
		// a menu without a single value is not offered (before the values are known, all are)
		const known = Object.keys(facets).length > 0;
		return out.filter((m) => !known || m.groups.some((g) => g.options.length || g.selected.length));
	});

	let view = $state<ViewState>(defaultState());
	let hydrated = $state(false);
	let rows = $state<SlimRow[]>([]);
	let facets = $state<Record<string, FacetOption[]>>({});
	let status = $state<'loading' | 'ready' | 'error'>('loading');
	let error = $state('');
	let attempt = $state(0);
	let numeric = $state<'all' | 'with' | 'without'>('all');
	let beyond = $state(0);
	let apsCeiling = $state(0);
	let downloading = $state(false);
	let tableEl = $state<HTMLElement | undefined>();
	let filtersEl = $state<HTMLDetailsElement | undefined>();
	/** on a narrow screen the APS control is folded away until asked for */
	let apsOpen = $state(false);

	onMount(() => {
		// data and chart library start downloading at once, in parallel
		if (site.data.manifest) warmAnalyte(site.data.manifest, analyte.analyte_id);
		void import('@observablehq/plot');
		view = decodeState(new URL(location.href).searchParams);
		// a link made before concepts were merged names a concept that no longer exists
		view.filters.concept = [...new Set(view.filters.concept.map((c) => currentConcept(c, site.data.stats?.renamed_concepts) ?? c))];
		// this page is one interferent: a filter on interferent or concept has no menu and no chip here,
		// so one carried in by a link is not applied unseen
		if (interferent) {
			view.filters.interferent = [];
			view.filters.concept = [];
		}
		if (view.aps !== null) view.aps = (view.apsKind ?? defaultSpec(analyte).kind) === 'absolute' ? (Number.isFinite(cleanAbsolute(view.aps)) ? cleanAbsolute(view.aps) : null) : clampAps(view.aps);
		// an absolute APS is in the analyte's reporting unit: a link that names another unit (an older
		// link, or one made before the unit text of the analyte changed) is read without it
		if (analyte.abs_unit && view.apsUnit !== null && view.apsUnit !== analyte.abs_unit) {
			view.apsUnit = null;
			view.aps = null;                  // its number was meant for that other unit
		}
		if (analyte.abs_unit && view.apsUnit === analyte.abs_unit) view.apsUnit = null;      // the reporting unit is never written
		hydrated = true;
		if (window.matchMedia('(max-width: 760px)').matches && filtersEl) filtersEl.open = false;
	});

	// keep the URL in step with the view, so any view can be shared
	$effect(() => {
		if (!hydrated) return;
		const qs = encodeState(view, new URL(location.href).searchParams).toString();
		const url = location.pathname + (qs ? `?${qs}` : '') + location.hash;
		if (url === location.pathname + location.search + location.hash) return;
		try {
			replaceState(url, {});
		} catch {
			history.replaceState(history.state, '', url);
		}
	});

	// The APS is a percentage or an absolute value in a unit, as the reader chooses. The units
	// offered are those in which the rows of this analyte report an absolute change.
	let allUnits = $state<{ unit: string; n: number }[]>([]);
	let unitsReady = $state(false);
	// The analyte's default may itself be a percentage or an absolute value; the URL holds only
	// what differs from it.
	const fallback = $derived(defaultSpec(analyte));
	const kind = $derived<'percent' | 'absolute'>(view.apsKind ?? fallback.kind);
	// an absolute APS is in the analyte's reporting unit; changes reported in another unit of the same kind are converted to it
	const unit = $derived(kind === 'absolute' ? (view.apsUnit ?? (fallback.kind === 'absolute' ? fallback.unit : null) ?? analyte.abs_unit ?? allUnits[0]?.unit ?? null) : null);
	const aps = $derived(
		view.aps ?? (kind === 'percent' ? analyte.aps_percent : fallback.kind === 'absolute' && unit === fallback.unit ? fallback.value : NaN)
	);
	const spec = $derived<ApsSpec>({ kind, value: aps, unit });
	const isCustom = $derived(!sameSpec(spec, fallback));
	$effect(() => {
		// only where the data does not say what the reporting unit is (an older data layer): keep the unit in the link
		if (hydrated && !analyte.abs_unit && kind === 'absolute' && view.apsUnit === null && unit && !(fallback.kind === 'absolute' && unit === fallback.unit)) view.apsUnit = unit;
	});
	function setAps(v: { kind: 'percent' | 'absolute'; value: number | null; unit: string | null }) {
		const def = fallback;
		view.apsKind = v.kind === def.kind ? null : v.kind;
		view.apsUnit = v.kind === 'absolute' && v.unit !== analyte.abs_unit && !(def.kind === 'absolute' && v.unit === def.unit) ? v.unit : null;
		// the default value of that kind and unit is not written to the URL
		const defValue = v.kind === 'percent' ? analyte.aps_percent : def.kind === 'absolute' && v.unit === def.unit ? def.value : NaN;
		view.aps = v.value === null || v.value === defValue ? null : v.value;
	}
	const changeUnit = $derived(kind === 'absolute' ? (unit ?? '') : '%');
	// The numbers follow the slider at once; the strip chart (thousands of marks) is redrawn
	// only when the slider rests, so dragging stays smooth.
	let chartAps = $state(NaN);
	$effect(() => {
		const target = aps;
		if (!Number.isFinite(untrack(() => chartAps))) {
			chartAps = target;
			return;
		}
		const t = setTimeout(() => (chartAps = target), 120);
		return () => clearTimeout(t);
	});
	const filterKey = $derived(JSON.stringify(view.filters));
	// every row with the change this kind of APS is compared with (null = cannot be judged)
	type JRow = SlimRow & { value: number | null };
	const jrows: JRow[] = $derived.by(() => {
		const k = kind;
		const u = unit;
		return rows.map((r) => ({ ...r, value: measuredValue(r, k, u) }));
	});

	$effect(() => {
		const manifest = site.data.manifest;
		if (!hydrated || !manifest) return;
		void attempt;
		const filters = JSON.parse(filterKey);
		let cancelled = false;
		if (!untrack(() => rows.length)) status = 'loading';
		analyteRows(manifest, analyte.analyte_id, filters, fixed)
			.then((r) => {
				if (cancelled) return;
				rows = r;
				status = 'ready';
			})
			.catch((e) => {
				if (cancelled) return;
				error = e?.message ?? String(e);
				status = 'error';
			});
		return () => {
			cancelled = true;
		};
	});
	$effect(() => {
		const manifest = site.data.manifest;
		if (!hydrated || !manifest) return;
		void attempt;
		analyteFacets(manifest, analyte.analyte_id, fixed).then((x) => (facets = x)).catch(() => {});
	});
	$effect(() => {
		// units of the whole analyte (or interferent), not of the filtered selection, so the list is stable
		const manifest = site.data.manifest;
		if (!hydrated || !manifest) return;
		void attempt;
		analyteRows(manifest, analyte.analyte_id, emptyFilters(), fixed).then((r) => { allUnits = unitCounts(r); unitsReady = true; }).catch(() => { unitsReady = true; });
	});

	function labelOf(key: FilterKey, value: string): string {
		if (key === 'interferent') return site.index?.interferentById.get(value)?.interferent_canonical ?? value;
		if (key === 'concept') return f.humanize(value);
		if (key === 'direction') return f.directionLabel(value);
		if (key === 'ref') return f.refStatusLabel(value);
		if (key === 'variant') return f.variantLabel(value);
		if (key === 'note') return NOTES[value]?.label ?? value;
		return f.isNotReported(value) ? f.NOT_REPORTED : value;
	}
	function setFilter(key: FilterKey, values: string[]) {
		view.filters[key] = values;
	}

	const summary = $derived(summarizeValues(jrows.map((r) => r.value), aps));
	const plottable = $derived(jrows.filter((r) => r.value !== null));
	$effect(() => {
		if (kind !== 'percent') return;
		const abs = plottable.map((r) => Math.abs(r.value!));
		apsCeiling = Math.max(untrack(() => apsCeiling), sliderMax(analyte.aps_percent, abs));
	});

	interface Group {
		key: string;
		label: string;
		rows: JRow[];
	}
	const groups = $derived.by(() => {
		const m = new Map<string, Group>();
		for (const r of jrows) {
			let g = m.get(r.interferent_id);
			if (!g) m.set(r.interferent_id, (g = { key: r.interferent_id, label: r.interferent_canonical, rows: [] }));
			g.rows.push(r);
		}
		return [...m.values()];
	});
	const ranked: Ranked[] = $derived(
		groups
			.map((g) => {
				const s = summarizeValues(g.rows.map((r) => r.value), aps);
				const sources = countSources(g.rows.filter((r) => r.value !== null));
				return { key: g.key, label: g.label, href: interferent ? undefined : `${base}/interferent/${g.key}/`, rows: s.rows, plottable: s.plottable, exceeds: s.exceeds, share: s.share, sources, thin: s.plottable > 0 && isThin(s.plottable, sources) };
			})
			.sort((a, b) => rank(a) - rank(b) || (b.share ?? -1) - (a.share ?? -1) || b.plottable - a.plottable || a.label.localeCompare(b.label))
	);
	/** well supported causes first, then thin evidence, then causes without a share */
	const rank = (r: Pick<Ranked, 'share' | 'thin'>) => (r.share === null ? 2 : r.thin ? 1 : 0);
	const rankedWithValues = $derived(ranked.filter((r) => r.share !== null));
	const solid = $derived(rankedWithValues.filter((r) => !r.thin));
	const thinCount = $derived(rankedWithValues.length - solid.length);
	const majority = $derived(solid.filter((r) => (r.share ?? 0) >= 0.5).length);
	const stripGroups = $derived.by(() => {
		const a = Number.isFinite(chartAps) ? chartAps : aps;
		return groups
			.map((g) => ({ g, s: summarizeValues(g.rows.map((r) => r.value), a), n: g.rows.filter((r) => r.value !== null).length }))
			.filter((x) => x.n > 0)
			.map((x) => ({ ...x, sources: countSources(x.g.rows.filter((r) => r.value !== null)) }))
			.sort((x, y) => Number(isThin(x.n, x.sources)) - Number(isThin(y.n, y.sources)) || (y.s.share ?? 0) - (x.s.share ?? 0) || y.s.plottable - x.s.plottable || x.g.label.localeCompare(y.g.label))
			.map(({ g, s, n, sources }) => ({ key: g.key, label: `${g.label}  ·  ${Number.isFinite(a) ? `${s.exceeds}/${s.plottable}` : n}${sources === null ? '' : `  ·  ${sourcesText(sources)}`}`, aps: a }));
	});
	const cut = (s: string | null, n = 70) => (f.isNotReported(s) ? f.NOT_REPORTED : s!.length > n ? s!.slice(0, n - 1) + '…' : s!);
	const stripPoints: StripPoint[] = $derived(
		plottable.map((r) => ({
			id: r.row_id,
			group: r.interferent_id,
			pct: r.value!,
			apart: r.sign_conflict === true,
			tip: `${f.change(r.value, spec)} · ${f.directionLabel(r.direction)}${r.sign_conflict ? `\n${CONFLICT_SHORT}` : ''}\nAnalyzer: ${cut(r.analyzer)}\nPlatform: ${cut(r.platform)}\n${r.doi ? `DOI ${r.doi}` : r.pmid ? `PMID ${r.pmid}` : 'Full reference only'}`
		}))
	);
	const stripTable = $derived(
		rankedWithValues.map((r) => {
			const own = groups.find((g) => g.key === r.key)!.rows.filter((x) => x.value !== null);
			// the sign of a conflicting row is not reliable, so it is no part of a signed summary
			const v = own.filter((x) => !x.sign_conflict).map((x) => x.value!).sort((a, b) => a - b);
			const signed = (x: number) => (v.length ? f.change(x, spec) : 'n/a');
			return [r.label, r.plottable, r.sources ?? 'n/a', r.exceeds, f.share(r.share), signed(v[0]), signed(quantile(v, 0.5)), signed(v[v.length - 1]), own.length - v.length];
		})
	);

	const KNOWN_DIRECTIONS = ['up', 'down', 'none', 'not_reported'];
	/** The direction a row is counted under; a row whose sign contradicts it is counted apart. */
	const countedAs = (r: SlimRow) => (r.sign_conflict ? 'sign_conflict' : (r.direction ?? 'not_reported'));
	const conflicts = $derived(rows.filter((r) => r.sign_conflict).length);
	const conflictsDrawn = $derived(plottable.filter((r) => r.sign_conflict).length);
	const directionLabel = (d: string) => (d === 'sign_conflict' ? CONFLICT_SHORT : f.directionLabel(d));
	const directionOrder = $derived.by(() => {
		const seen = new Set(rows.map(countedAs));
		return [...KNOWN_DIRECTIONS.filter((d) => seen.has(d)), ...[...seen].filter((d) => !KNOWN_DIRECTIONS.includes(d)).sort()];
	});
	const directionRows: DirectionRow[] = $derived(
		[...groups]
			.sort((a, b) => b.rows.length - a.rows.length)
			.map((g) => {
				const counts: Record<string, number> = {};
				for (const r of g.rows) counts[countedAs(r)] = (counts[countedAs(r)] ?? 0) + 1;
				return { key: g.key, label: g.label, total: g.rows.length, counts };
			})
	);
	const topDirection = $derived.by(() => {
		const totals: Record<string, number> = {};
		for (const r of rows) if (!r.sign_conflict) totals[countedAs(r)] = (totals[countedAs(r)] ?? 0) + 1;
		return Object.entries(totals).sort((a, b) => b[1] - a[1])[0] ?? null;
	});

	const tableRows = $derived(numeric === 'all' ? jrows : jrows.filter((r) => (r.value !== null) === (numeric === 'with')));
	const apsText = $derived(`${f.apsSpec(spec)} APS${isCustom ? ' (custom)' : ' (default)'}`);
	const unset = $derived(kind === 'absolute' && !Number.isFinite(aps));
	// what a row needs to be judged, in words
	const needs = $derived(kind === 'absolute' ? `an absolute change in ${unit ?? 'the chosen unit'}` : 'a numeric percent change');
	const live = $derived(
		status !== 'ready' ? '' : unset ? `${f.int(rows.length)} evidence ${rows.length === 1 ? 'row' : 'rows'}. Enter an absolute APS to judge them.` : `${f.int(rows.length)} evidence ${rows.length === 1 ? 'row' : 'rows'}. ${f.int(summary.exceeds)} of ${f.int(summary.plottable)} numeric results exceed the ${apsText}.`
	);
	const plottableSources = $derived(countSources(plottable));
	const chartCaption = $derived(
		unset
			? `No absolute APS has been entered, so no row is judged yet. ${f.int(plottable.length)} of ${f.int(rows.length)} rows report ${needs}.`
			: `n = ${f.int(summary.plottable)} results with ${needs}${plottableSources === null ? '' : `, from ${sourcesText(plottableSources)}`}, judged against the ${apsText}. ${f.int(summary.notPlottable)} ${summary.notPlottable === 1 ? 'row has' : 'rows have'} none and ${summary.notPlottable === 1 ? 'is' : 'are'} not drawn.`
	);

	const rankTitle = $derived(
		unset
			? 'Enter an absolute APS to rank the interferents'
			: solid.length
				? `${majority} of ${solid.length} interferents${thinCount ? ' with enough evidence' : ''} exceed the ${f.apsSpec(spec)} APS in at least half of their numeric results`
				: rankedWithValues.length
					? 'No interferent has enough numeric results from independent sources for a ranking'
					: `No interferent has ${needs}`
	);
	const rankCaption = $derived(
		`${chartCaption}${thinCount && !unset ? ` ${f.int(thinCount)} ${thinCount === 1 ? 'interferent rests' : 'interferents rest'} on thin evidence (${THIN_TEXT}) and ${thinCount === 1 ? 'is' : 'are'} listed apart.` : ''}`
	);

	function listNotPlottable() {
		numeric = 'without';
		tableEl?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}
	function listConflicts() {
		numeric = 'all';
		view.filters = { ...emptyFilters(), note: ['sign_conflict'] };
		tableEl?.scrollIntoView({ behavior: 'smooth', block: 'start' });
	}
	async function download() {
		const manifest = site.data.manifest;
		if (!manifest || downloading) return;
		downloading = true;
		try {
			let out = await exportRows(manifest, analyte.analyte_id, view.filters, fixed, spec, location.href);
			if (numeric !== 'all') out = out.filter((r) => (measuredValue(r as unknown as SlimRow, kind, unit) !== null) === (numeric === 'with'));
			const cols = out.length ? Object.keys(out[0]) : [];
			// the byte order mark makes spreadsheet programs read the file as UTF-8 (µ, ±, accents)
			saveText(`cled_${interferent?.interferent_id ?? analyte.analyte_id}_${out.length}_rows.csv`, 'text/csv;charset=utf-8', ['\ufeff', f.toCsv(cols, out)]);
		} catch (e: any) {
			error = e?.message ?? String(e);
		} finally {
			downloading = false;
		}
	}
</script>

<div class="toolbar">
	<div class="wrap bar">
		<button type="button" class="btn apsbtn" aria-expanded={apsOpen} aria-controls="aps-box" onclick={() => (apsOpen = !apsOpen)} data-testid="aps-toggle">APS {Number.isFinite(aps) ? f.apsSpec(spec) : 'not set'}</button>
		<div id="aps-box" class="apsbox" class:open={apsOpen}>
			<ApsControl {spec} {fallback} max={apsCeiling || 20} units={allUnits} unitsReady={unitsReady} onchange={setAps} />
		</div>
		<details class="filters" open bind:this={filtersEl}>
			<summary class="btn">Filters{#if activeFilterCount(view.filters)}<span class="n">{activeFilterCount(view.filters)}</span>{/if}</summary>
			<div class="menus">
				{#each menus as m (m.label)}
					<FilterMenu label={m.label} groups={m.groups} onchange={(key, v) => setFilter(key as FilterKey, v)} />
				{/each}
			</div>
		</details>
	</div>
</div>

<div class="wrap body">
	<p class="live" aria-live="polite" role="status" data-testid="result-summary">{live}</p>
	{#if activeFilterCount(view.filters)}
		<ul class="chips" aria-label="Active filters">
			{#each facetKeys as key (key)}
				{#each view.filters[key] as v (v)}
					<li><button type="button" onclick={() => setFilter(key, view.filters[key].filter((x) => x !== v))} aria-label="Remove filter {FACET_LABELS[key]}: {labelOf(key, v)}"><span class="k">{FACET_LABELS[key]}</span> <span class="v">{labelOf(key, v)}</span> <span aria-hidden="true">×</span></button></li>
				{/each}
			{/each}
			<li><button type="button" class="clear" onclick={() => (view.filters = emptyFilters())}>Clear all</button></li>
		</ul>
	{/if}

	{#if !site.data.manifest}
		<StateBlock kind="error" message="The data manifest could not be read." />
	{:else if status === 'error'}
		<StateBlock kind="error" message={error} onretry={() => (attempt += 1)} />
	{:else if status === 'loading'}
		<StateBlock kind="loading" message="Loading evidence" height={360} />
	{:else if rows.length === 0}
		<StateBlock kind="empty" message="No evidence row matches these filters. Remove a filter to see more." />
	{:else}
		{#if !interferent}
			<ChartFrame
				title={rankTitle}
				caption={rankCaption}
				columns={['Interferent', 'Rows', 'Numeric results', 'Sources', 'Exceed APS', 'Share', 'Evidence']}
				rows={ranked.map((r) => [r.label, r.rows, r.plottable, r.sources ?? 'n/a', r.exceeds, f.share(r.share), r.share === null ? 'n/a' : r.thin ? 'thin' : 'enough to rank'])}
			>
				<RankedBars items={ranked} />
			</ChartFrame>
		{/if}

		{#if plottable.length > 0}
			<ChartFrame
				image
				title={unset ? `${f.int(plottable.length)} rows report an absolute change in ${unit ?? 'the chosen unit'}` : `${f.int(summary.exceeds)} of ${f.int(summary.plottable)} numeric results exceed the ${f.apsSpec(spec)} APS`}
				alt="Strip chart of {kind === 'absolute' ? 'absolute' : 'percent'} change per interferent. {unset ? 'No APS band is drawn.' : `${f.int(summary.exceeds)} of ${f.int(summary.plottable)} numeric results lie outside the band of plus or minus ${f.apsSpec(spec)}.`} Use View as table for the numbers."
				caption="{chartCaption} Each mark is one evidence row{unset ? '' : `; the shaded band is ±${f.apsSpec(spec)}. ◆ outside the band, ○ inside`}.{conflictsDrawn ? ` × direction and sign disagree.` : ''}"
				columns={['Interferent', 'Numeric results', 'Sources', 'Exceed APS', 'Share', 'Minimum', 'Median', 'Maximum', CONFLICT_SHORT]}
				rows={stripTable}
			>
				{#snippet controls()}
					{#if kind === 'percent'}
						<div class="scale" role="group" aria-label="Axis scale">
							<button class="btn" type="button" aria-pressed={view.scale === 'symlog'} onclick={() => (view.scale = 'symlog')}>Symmetric log</button>
							<button class="btn" type="button" aria-pressed={view.scale === 'linear'} onclick={() => (view.scale = 'linear')}>Linear, clipped</button>
						</div>
					{/if}
				{/snippet}
				<!-- absolute changes are small numbers of one unit: a linear axis, never the percent-tuned log axis -->
				<EffectStrip points={stripPoints} groups={stripGroups} scale={kind === 'absolute' ? 'linear' : view.scale} unit={changeUnit} unitText={kind === 'absolute' ? f.absUnit(unit) : '%'} least={kind === 'absolute' ? 0 : 1} bind:beyond onselect={(id) => drawerRow.set({ id, spec })} />
				{#snippet extra()}
					{#if conflictsDrawn > 0}<span data-testid="conflict-note"><strong>{f.int(conflictsDrawn)} {conflictsDrawn === 1 ? 'result is' : 'results are'} drawn as × because the stated direction and the sign disagree.</strong> The side of zero is not reliable; {conflictsDrawn === 1 ? 'it is' : 'they are'} judged against the APS by the size as recorded. {#if view.filters.note.join() !== 'sign_conflict'}<button type="button" class="linkbtn" onclick={listConflicts}>List {conflictsDrawn === 1 ? 'this row' : 'these rows'}</button>.{/if}</span>{/if}
					{#if (view.scale === 'linear' || kind === 'absolute') && beyond > 0}<strong data-testid="beyond-note">{f.int(beyond)} {beyond === 1 ? 'value' : 'values'} beyond axis, drawn as ▶ at the edge.</strong>{/if}
					{#if rows.length - plottable.length > 0}<button type="button" class="linkbtn" onclick={listNotPlottable}>List the {f.int(rows.length - plottable.length)} rows without {kind === 'absolute' ? `an absolute change in ${unit ?? 'the chosen unit'}` : 'a numeric value'}</button>.{/if}
				{/snippet}
			</ChartFrame>
		{:else}
			<div class="chartless">
				<StateBlock kind="empty" message="None of the {f.int(rows.length)} rows in this selection reports {needs}, so there is nothing to plot. They are listed in the table below." />
			</div>
		{/if}

		<ChartFrame
			title={topDirection ? `${f.directionLabel(topDirection[0])} is the most common reported direction (${f.int(topDirection[1])} of ${f.int(rows.length)} rows)` : 'Reported direction of effect'}
			caption="n = {f.int(rows.length)} rows, all rows of the selection (direction does not depend on the APS).{conflicts ? ` ${f.int(conflicts)} ${conflicts === 1 ? 'row is' : 'rows are'} counted under no direction: ${CONFLICT_LONG}` : ''}"
			columns={['Interferent', ...directionOrder.map(directionLabel), 'Rows']}
			rows={directionRows.map((r) => [r.label, ...directionOrder.map((d) => r.counts[d] ?? 0), r.total])}
		>
			<DirectionBars items={directionRows} order={directionOrder} />
		</ChartFrame>

		<section bind:this={tableEl} class="evidence" aria-labelledby="evidence-h">
			<div class="ehead">
				<h2 class="h3" id="evidence-h">Evidence rows <span class="muted">{f.int(tableRows.length)}</span></h2>
				<div class="eactions">
					<div class="seg" role="group" aria-label="Rows to list">
						<button class="btn" type="button" aria-pressed={numeric === 'all'} onclick={() => (numeric = 'all')}>All</button>
						<button class="btn" type="button" aria-pressed={numeric === 'with'} onclick={() => (numeric = 'with')}>{kind === 'absolute' ? `In ${unit ?? 'the unit'}` : 'Numeric'}</button>
						<button class="btn" type="button" aria-pressed={numeric === 'without'} onclick={() => (numeric = 'without')} data-testid="only-not-plottable">{kind === 'absolute' ? 'Not judged' : 'Not plottable'}</button>
					</div>
					<button class="btn" type="button" onclick={download} disabled={downloading} data-testid="download-csv">{downloading ? 'Preparing…' : 'Download CSV'}</button>
				</div>
			</div>
			{#if tableRows.length}
				<EvidenceTable rows={tableRows} {spec} showInterferent={!interferent} variantLabel={analyte.variant_label} />
			{:else}
				<StateBlock kind="empty" message="No row of this kind in the selection." />
			{/if}
		</section>
		<Sources {rows} name={interferent?.interferent_id ?? analyte.analyte_id} label={interferent ? `${interferent.interferent_canonical} on ${analyte.component}` : analyte.component} />
	{/if}
</div>

<style>
	.toolbar {
		position: sticky;
		top: var(--nav-h);
		z-index: 20;
		background: var(--nav-bg);
		-webkit-backdrop-filter: saturate(180%) blur(20px);
		backdrop-filter: saturate(180%) blur(20px);
		border-bottom: 1px solid var(--hairline);
		padding: 10px 0;
	}
	.bar {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		gap: 10px 28px;
	}
	.filters > summary {
		display: none;
		list-style: none;
	}
	.filters > summary::-webkit-details-marker {
		display: none;
	}
	.filters .n {
		font-weight: 600;
	}
	.menus {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.apsbtn {
		display: none;
	}
	/* narrow screens: one row with two buttons; each opens its controls below */
	@media (max-width: 760px) {
		.toolbar {
			padding: 8px 0;
		}
		.bar {
			gap: 8px;
		}
		.apsbtn {
			display: inline-flex;
		}
		.apsbtn[aria-expanded='true'] {
			border-color: var(--accent);
		}
		.apsbox {
			display: none;
		}
		.apsbox.open {
			display: block;
			order: 3;
			width: 100%;
		}
		.filters > summary {
			display: inline-flex;
			width: max-content;
		}
		.filters[open] > summary {
			margin-bottom: 10px;
		}
		.filters[open] {
			width: 100%;
			order: 4;
		}
	}
	.body {
		padding-top: 28px;
		padding-bottom: var(--section);
	}
	.live {
		color: var(--text-2);
		font-size: 0.9375rem;
		min-height: 1.5em;
		margin-bottom: 16px;
	}
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		list-style: none;
		margin: 0 0 28px;
		padding: 0;
	}
	.chips button {
		display: inline-flex;
		gap: 6px;
		align-items: baseline;
		max-width: min(520px, 86vw);
		padding: 5px 12px;
		border: 0;
		border-radius: 980px;
		background: var(--bg-2);
		font-size: 0.8125rem;
		cursor: pointer;
	}
	.chips .k {
		color: var(--text-2);
		flex: none;
	}
	.chips .v {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.chips .clear {
		background: none;
		color: var(--link);
	}
	.scale {
		display: flex;
		gap: 8px;
		margin-bottom: 12px;
	}
	.linkbtn {
		border: 0;
		background: none;
		padding: 0;
		color: var(--link);
		font-size: inherit;
		cursor: pointer;
		text-decoration: underline;
	}
	.chartless {
		margin-bottom: 56px;
	}
	.ehead {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		align-items: center;
		gap: 12px;
		margin-bottom: 16px;
	}
	.ehead h2 .muted {
		font-weight: 400;
	}
	.eactions,
	.seg {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.evidence {
		scroll-margin-top: 140px;
	}
</style>
