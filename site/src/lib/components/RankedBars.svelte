<script lang="ts">
	import * as f from '$lib/format';
	import { sourcesText, THIN_TEXT } from '$lib/evidence';

	export interface Ranked {
		key: string;
		label: string;
		href?: string;
		rows: number;
		plottable: number;
		exceeds: number;
		share: number | null;
		/** distinct sources of the numeric results */
		sources: number | null;
		/** too few results or sources for the share to say much */
		thin: boolean;
	}
	/** Expected in order: well supported causes, then thin ones, then those without numeric values. */
	let { items }: { items: Ranked[] } = $props();
	const firstThin = $derived(items.findIndex((i) => i.thin && i.share !== null));
</script>

<ol class="bars">
	{#each items as it, i (it.key)}
		{#if i === firstThin}
			<li class="split" data-testid="thin-heading"><strong>Thin evidence</strong> <span class="muted">{THIN_TEXT}. The shares below say little and are not ranked with the others.</span></li>
		{/if}
		<li class:thin={it.thin && it.share !== null}>
			<div class="label">
				{#if it.href}<a href={it.href}>{it.label}</a>{:else}<span>{it.label}</span>{/if}
				<span class="val">
					{#if it.share === null}
						<span class="muted">no numeric values · {f.int(it.rows)} {it.rows === 1 ? 'row' : 'rows'}</span>
					{:else}
						<strong>{f.share(it.share)}</strong> <span class="muted">{f.int(it.exceeds)} of {f.int(it.plottable)}{it.sources !== null ? ` · ${sourcesText(it.sources)}` : ''}</span>
					{/if}
				</span>
			</div>
			<div class="track" aria-hidden="true">{#if it.share !== null}<div class="fill" style="width:{Math.max(it.share * 100, it.exceeds ? 0.6 : 0)}%"></div>{/if}</div>
		</li>
	{/each}
</ol>

<style>
	.bars {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 14px;
	}
	.split {
		margin-top: 14px;
		padding-top: 14px;
		border-top: 1px solid var(--hairline);
		font-size: 0.8125rem;
	}
	.thin .fill {
		/* the same share, drawn as a pattern: present, but not to be compared with the solid bars */
		background: repeating-linear-gradient(135deg, var(--exceeds) 0 3px, transparent 3px 6px);
	}
	.label {
		display: flex;
		justify-content: space-between;
		align-items: baseline;
		gap: 16px;
		font-size: 0.9375rem;
		margin-bottom: 5px;
	}
	.label a {
		color: var(--text);
	}
	.val {
		flex: none;
		font-size: 0.8125rem;
	}
	.track {
		height: 8px;
		border-radius: 4px;
		background: var(--bg-2);
		box-shadow: inset 0 0 0 1px var(--hairline);
		overflow: hidden;
	}
	.fill {
		height: 100%;
		background: var(--exceeds);
		border-radius: 4px;
		transition: width var(--dur) var(--ease);
	}
</style>
