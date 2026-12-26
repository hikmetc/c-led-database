<script lang="ts">
	import PlotFigure from './PlotFigure.svelte';
	import { clipBound, jitter, symlogTicks } from '$lib/scales';

	export interface StripPoint {
		id: string;
		group: string;
		pct: number;
		tip: string;
		/** set when the row is judged by something other than this plotted value against the band */
		exceeds?: boolean;
		/** the side of zero is not reliable (direction and sign disagree): drawn apart, in neither colour */
		apart?: boolean;
	}
	export interface StripGroup {
		key: string;
		label: string;
		aps: number;
	}
	let { points, groups, scale, onselect, beyond = $bindable(0), unit = '%', unitText, least = 1 }: {
		points: StripPoint[];
		groups: StripGroup[];
		scale: 'symlog' | 'linear';
		onselect?: (id: string) => void;
		/** number of values drawn at the axis edge (linear scale only) */
		beyond?: number;
		/** unit of the plotted change: '%' or the unit of an absolute APS */
		unit?: string;
		/** the unit as written on the axis, where that differs from `unit` */
		unitText?: string;
		/** smallest half-width of the axis: 1 for percentages, 0 for absolute changes */
		least?: number;
	} = $props();

	const layout = $derived.by(() => {
		const values = points.map((p) => p.pct);
		const maxAps = Math.max(least, ...groups.map((g) => g.aps).filter(Number.isFinite));
		let lo = Math.min(-maxAps * 1.5, ...values);
		let hi = Math.max(maxAps * 1.5, ...values);
		if (scale === 'linear') {
			const bound = clipBound(values, maxAps, 0.95, least);
			lo = Math.max(lo, -bound);
			hi = Math.min(hi, bound);
		}
		if (!(hi > lo)) {
			// every value is the same (for example all 0): give the axis some width
			const pad = Math.abs(hi) || 1;
			lo -= pad;
			hi += pad;
		}
		const apsOf = new Map(groups.map((g) => [g.key, g.aps]));
		let n = 0;
		const data = points.map((p) => {
			const clipped = p.pct > hi ? 1 : p.pct < lo ? -1 : 0;
			if (clipped) n += 1;
			return { ...p, x: clipped > 0 ? hi : clipped < 0 ? lo : p.pct, y: jitter(p.id), clipped, exceeds: p.exceeds ?? Math.abs(p.pct) > (apsOf.get(p.group) ?? Infinity), judged: p.exceeds != null || !Number.isNaN(apsOf.get(p.group) ?? Infinity) };
		});
		return { data, lo, hi, n };
	});
	$effect(() => {
		beyond = layout.n;
	});

	const fmt = $derived(new Intl.NumberFormat('en-US', unit === '%' ? { maximumFractionDigits: 1 } : { maximumSignificantDigits: 3 }));
	function build(Plot: typeof import('@observablehq/plot'), width: number) {
		const { data, lo, hi } = layout;
		const single = groups.length === 1;
		const rowH = single ? 150 : 56;
		const maxChars = Math.max(18, Math.floor(width / 6.6));
		const short = (s: string) => (s.length > maxChars ? s.slice(0, maxChars - 1) + '…' : s);
		const plain = data.filter((d) => !d.apart && !d.clipped);
		const within = plain.filter((d) => d.judged && !d.exceeds);
		// no APS entered: the marks are drawn, but in neither the "within" nor the "exceeds" colour
		const unjudged = plain.filter((d) => !d.judged);
		const exceeds = plain.filter((d) => d.judged && d.exceeds);
		const apart = data.filter((d) => d.apart && !d.clipped);
		const clipped = data.filter((d) => d.clipped);
		return {
			width,
			height: 30 + groups.length * rowH + 44,
			marginTop: 30,
			marginBottom: 44,
			marginLeft: 10,
			marginRight: 14,
			style: { background: 'transparent', color: 'var(--text-2)', fontFamily: 'inherit', fontSize: '12px', overflow: 'visible' },
			x: {
				type: scale === 'symlog' ? 'symlog' : 'linear',
				...(scale === 'symlog' ? { constant: 1, ticks: symlogTicks(lo, hi) } : { ticks: Math.max(4, Math.floor(width / 110)) }),
				domain: [lo, hi],
				tickFormat: (d: number) => (d > 0 ? '+' : d < 0 ? '−' : '') + fmt.format(Math.abs(d)),
				label: scale === 'symlog' ? `Change in measured value, ${unitText ?? unit} (symmetric log scale)` : `Change in measured value, ${unitText ?? unit} (linear scale, clipped)`,
				labelAnchor: 'center',
				tickSize: 4
			},
			y: { axis: null, domain: [-0.25, 1.25] },
			fy: { domain: groups.map((g) => g.key), axis: null, padding: single ? 0 : 0.42 },
			marks: [
				Plot.rect(groups.filter((g) => Number.isFinite(g.aps)), { x1: (g: any) => Math.max(lo, -g.aps), x2: (g: any) => Math.min(hi, g.aps), fy: 'key', fill: 'var(--band)' }),
				Plot.ruleX([0], { stroke: 'var(--control)', strokeOpacity: 0.6 }),
				Plot.dot(within, { x: 'x', y: 'y', fy: 'group', r: 2.4, fill: 'none', stroke: 'var(--within)', strokeWidth: 1.1 }),
				Plot.dot(unjudged, { x: 'x', y: 'y', fy: 'group', r: 2.4, fill: 'none', stroke: 'var(--control)', strokeWidth: 1.1 }),
				Plot.dot(exceeds, { x: 'x', y: 'y', fy: 'group', r: 3, symbol: 'diamond', fill: 'var(--exceeds)', fillOpacity: 0.85 }),
				Plot.dot(apart, { x: 'x', y: 'y', fy: 'group', r: 3.4, symbol: 'times', stroke: 'var(--text)', strokeWidth: 1.4 }),
				Plot.dot(clipped, { x: 'x', y: 'y', fy: 'group', r: 4.5, symbol: 'triangle', rotate: (d: any) => (d.clipped > 0 ? 90 : -90), fill: (d: any) => (d.judged && !d.apart ? 'var(--exceeds)' : 'var(--control)'), stroke: 'var(--text)', strokeWidth: 1 }),
				Plot.text(groups, { fy: 'key', text: (g: any) => short(g.label), frameAnchor: 'top-left', dy: -13, dx: -2, fontSize: 12.5, fill: 'var(--text)', textAnchor: 'start' }),
				Plot.tip(data, Plot.pointer({ x: 'x', y: 'y', fy: 'group', title: 'tip', maxRadius: 28, fill: 'var(--bg)', stroke: 'var(--control)', textPadding: 10, lineWidth: 24 }))
			]
		};
	}
</script>

<PlotFigure {build} onpick={onselect ? (d) => onselect(d.id) : undefined} />
