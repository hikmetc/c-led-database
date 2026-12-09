<script lang="ts">
	import { APS_MAX, APS_MIN, APS_STEP, clampAps, cleanAbsolute, sameSpec, type ApsSpec } from '$lib/aps';
	import * as f from '$lib/format';

	/**
	 * The APS the rows are judged against: a percentage, or an absolute value in one of the units
	 * in which the rows report an absolute change. `onchange` receives null for "back to default".
	 */
	let { spec, fallback, max, units, unitsReady = true, onchange }: {
		spec: ApsSpec;
		/** the analyte's default APS */
		fallback: ApsSpec;
		max: number;
		units: { unit: string; n: number }[];
		/** false until the units of the analyte are known */
		unitsReady?: boolean;
		onchange: (v: { kind: 'percent' | 'absolute'; value: number | null; unit: string | null }) => void;
	} = $props();
	const uid = $props.id();
	const absolute = $derived(spec.kind === 'absolute');
	const isDefault = $derived(sameSpec(spec, fallback));

	function setPercent(el: HTMLInputElement) {
		const n = Number(el.value);
		const v = Number.isFinite(n) && n > 0 ? clampAps(n) : NaN;
		// an unusable entry (0, a negative number) is not left standing in the box as if it applied;
		// a usable one is shown as it is applied (clamped to the allowed range and step)
		el.value = String(Number.isFinite(v) ? v : spec.value);
		if (Number.isFinite(v)) onchange({ kind: 'percent', value: v, unit: null });
	}
	let rejected = $state('');
	function setAbsolute(el: HTMLInputElement) {
		const raw = el.value;
		const v = cleanAbsolute(Number(String(raw).replace(',', '.')));
		// an unusable entry (0, a negative number) is not left standing in the box as if it applied
		rejected = raw.trim() !== '' && !Number.isFinite(v) ? 'The APS must be a number greater than 0.' : '';
		if (raw.trim() === '') onchange({ kind: 'absolute', value: null, unit: spec.unit });       // emptied on purpose: no APS entered
		else if (!Number.isFinite(v)) el.value = Number.isFinite(spec.value) ? String(spec.value) : '';
		else onchange({ kind: 'absolute', value: v, unit: spec.unit });
	}
	function setUnit(unit: string) {
		// a number entered for one unit means nothing in another; the default unit brings its default value back
		rejected = '';
		onchange({ kind: 'absolute', value: null, unit: unit || null });
	}
	const noUnits = $derived(unitsReady && !units.length && !absolute);
	function setKind(kind: 'percent' | 'absolute') {
		rejected = '';
		if (kind === spec.kind || (kind === 'absolute' && noUnits)) return;
		// the number of one kind means nothing in the other, so it is not carried over
		if (kind === fallback.kind) return onchange({ kind, value: null, unit: fallback.unit });
		onchange(kind === 'percent' ? { kind, value: null, unit: null } : { kind, value: null, unit: units[0]?.unit ?? null });
	}
</script>

<div class="aps" data-testid="aps-control">
	<span class="name" id="{uid}-l">APS</span>
	<div class="kind" role="group" aria-labelledby="{uid}-l">
		<button type="button" class="btn" aria-pressed={!absolute} onclick={() => setKind('percent')} data-testid="aps-kind-percent">Percent</button>
		<button type="button" class="btn" aria-pressed={absolute} aria-disabled={noUnits} aria-describedby={noUnits ? `${uid}-none` : undefined} onclick={() => setKind('absolute')} data-testid="aps-kind-absolute">Absolute</button>
	</div>
	{#if !absolute}
		<input
			id="{uid}-r"
			type="range"
			min={APS_MIN}
			max={Math.max(max, spec.value)}
			step={APS_STEP}
			value={spec.value}
			oninput={(e) => setPercent(e.currentTarget)}
			aria-label="Analytical performance specification, percent (slider)"
		/>
		<span class="field">
			<input id="{uid}-n" type="number" min={APS_MIN} max={APS_MAX} step={APS_STEP} value={spec.value} onchange={(e) => setPercent(e.currentTarget)} inputmode="decimal" aria-label="Analytical performance specification, percent" data-testid="aps-input" />
			<span aria-hidden="true">%</span>
		</span>
	{:else}
		<span class="field">
			<input id="{uid}-n" type="number" min="0" step="any" value={Number.isFinite(spec.value) ? spec.value : ''} placeholder="value" onchange={(e) => setAbsolute(e.currentTarget)} inputmode="decimal" aria-label="Analytical performance specification, absolute value" data-testid="aps-input" />
			<select aria-label="Unit of the absolute APS" value={spec.unit ?? ''} onchange={(e) => setUnit(e.currentTarget.value)} data-testid="aps-unit">
				{#if spec.unit && !units.some((u) => u.unit === spec.unit)}<option value={spec.unit}>{spec.unit} (0 rows)</option>{/if}
				{#each units as u (u.unit)}<option value={u.unit}>{u.unit} ({f.int(u.n)} rows)</option>{/each}
			</select>
		</span>
	{/if}
	{#if noUnits}<span class="caption" id="{uid}-none">No row of this analyte reports an absolute change in a recognised unit, so an absolute APS cannot be used here.</span>{/if}
	{#if rejected}<span class="caption" role="alert">{rejected}</span>{/if}
	<span class="state caption" data-testid="aps-state">
		{#if isDefault}
			Default APS
		{:else if absolute}
			{Number.isFinite(spec.value) ? 'Custom, absolute' : 'Enter an absolute APS'} (default {f.apsSpec(fallback)})
			<button type="button" class="reset" onclick={() => { rejected = ''; onchange({ kind: fallback.kind, value: null, unit: fallback.unit }); }}>Reset</button>
		{:else}
			Custom (default {f.apsSpec(fallback)})
			<button type="button" class="reset" onclick={() => { rejected = ''; onchange({ kind: fallback.kind, value: null, unit: fallback.unit }); }}>Reset</button>
		{/if}
	</span>
</div>

<style>
	.aps {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 12px;
	}
	.name {
		font-weight: 600;
		font-size: 0.875rem;
	}
	input[type='range'] {
		width: clamp(110px, 22vw, 220px);
		accent-color: var(--accent);
	}
	.field {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 0.875rem;
	}
	input[type='number'] {
		width: 76px;
		height: 34px;
		padding: 0 8px;
		border: 1px solid var(--control);
		border-radius: 9px;
		background: var(--bg);
		font-size: 0.9375rem;
	}
	.kind {
		display: inline-flex;
		gap: 4px;
	}
	.kind .btn {
		height: 34px;
		padding: 0 10px;
		font-size: 0.8125rem;
	}
	select {
		height: 34px;
		padding: 0 8px;
		border: 1px solid var(--control);
		border-radius: 9px;
		background: var(--bg);
		color: inherit;
		font-size: 0.875rem;
	}
	.kind .btn[aria-disabled='true'] {
		opacity: 0.5;
		cursor: not-allowed;
	}
	.reset {
		border: 0;
		background: none;
		color: var(--link);
		cursor: pointer;
		padding: 2px 4px;
		font-size: inherit;
	}
	.reset:hover {
		text-decoration: underline;
	}
</style>
