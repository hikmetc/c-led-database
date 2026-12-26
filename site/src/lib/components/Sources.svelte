<script lang="ts">
	import { getSite } from '$lib/context';
	import type { SlimRow } from '$lib/types';
	import { sourceIndex } from '$lib/data/queries';
	import { toRis, type SourceRecord } from '$lib/reference';
	import { saveText } from '$lib/download';
	import * as f from '$lib/format';
	import StateBlock from './StateBlock.svelte';

	/** The distinct sources behind some rows, with the number of rows each of them gives. */
	let { rows, name, label }: {
		rows: SlimRow[];
		/** file name part, the id of the page */
		name: string;
		/** what the rows are about, for the note in the RIS file */
		label: string;
	} = $props();
	const site = getSite();
	const PAGE = 15;
	let index = $state<Map<string, SourceRecord> | null>(null);
	let error = $state('');
	let open = $state(false);
	let all = $state(false);

	const counts = $derived.by(() => {
		const m = new Map<string, { rows: number; numeric: number }>();
		for (const r of rows) {
			if (!r.source_id) continue;
			const c = m.get(r.source_id) ?? { rows: 0, numeric: 0 };
			c.rows += 1;
			if (r.pct_change !== null) c.numeric += 1;
			m.set(r.source_id, c);
		}
		return [...m].map(([id, c]) => ({ id, ...c })).sort((a, b) => b.rows - a.rows || a.id.localeCompare(b.id));
	});
	const shown = $derived(all ? counts : counts.slice(0, PAGE));

	async function load() {
		if (!site.data.manifest) return;
		error = '';
		try {
			index = await sourceIndex(site.data.manifest);
		} catch (e: any) {
			error = e?.message ?? String(e);
		}
	}
	$effect(() => {
		if (open && !index && !error) void load();
	});
	function ris() {
		if (!index) return;
		const v = site.data.manifest?.data_version;
		const n = new Map(counts.map((c) => [c.id, c.rows]));
		const list = counts.map((c) => index!.get(c.id)).filter((s): s is SourceRecord => !!s);
		const state = v?.date ? `, data of ${v.date}${v.commit ? `, commit ${v.commit.slice(0, 7)}` : ''}` : '';
		saveText(`cled_${name}_${list.length}_sources.ris`, 'application/x-research-info-systems;charset=utf-8', [
			toRis(list, (s) => `EFLM Laboratory Error Database: ${n.get(s.source_id)} evidence row(s) on ${label}${state}. The database holds the reference as one text; it stands in the title field, without its DOI, which has a field of its own.`)
		]);
	}
</script>

{#if counts.length}
	<section class="sources" aria-labelledby="sources-h" data-testid="sources">
		<h2 class="h3" id="sources-h">Sources <span class="muted">{f.int(counts.length)}</span></h2>
		<p class="caption">Distinct publications behind the {f.int(rows.length)} {rows.length === 1 ? 'row' : 'rows'} of this selection. A publication counts once, whichever identifier its rows carry.</p>
		<details bind:open>
			<summary class="btn">{open ? 'Hide the list' : 'Show the list'}</summary>
			{#if error}
				<StateBlock kind="error" message={error} onretry={load} />
			{:else if !index}
				<StateBlock kind="loading" message="Loading the sources" height={160} />
			{:else}
				<div class="act">
					<button type="button" class="btn" onclick={ris} data-testid="download-ris">Download RIS ({f.int(counts.length)})</button>
					<span class="caption">For reference managers. The database holds each reference as one text, so the whole text is in the title field; use the DOI to complete the record.</span>
				</div>
				<ol>
					{#each shown as c (c.id)}
						{@const s = index.get(c.id)}
						<li>
							<span class="ref">{s?.reference_full ?? s?.citation ?? 'Reference not found'}</span>
							<span class="caption meta">
								<span>{f.int(c.rows)} {c.rows === 1 ? 'row' : 'rows'}, {f.int(c.numeric)} with a percent change</span>
								{#if s?.doi}<a href={f.doiUrl(s.doi)} rel="noopener">DOI {s.doi}</a>{/if}
								{#if s?.pmid}<a href={f.pmidUrl(s.pmid)} rel="noopener">PMID {s.pmid}</a>{/if}
								{#if s && !s.doi && !s.pmid}<span>No DOI or PubMed ID recorded</span>{/if}
							</span>
						</li>
					{/each}
				</ol>
				{#if counts.length > PAGE}
					<button type="button" class="btn" onclick={() => (all = !all)}>{all ? `Show the first ${PAGE}` : `Show all ${f.int(counts.length)}`}</button>
				{/if}
			{/if}
		</details>
	</section>
{/if}

<style>
	.sources {
		margin-top: 56px;
	}
	h2 .muted {
		font-weight: 400;
	}
	h2 {
		margin-bottom: 6px;
	}
	summary {
		list-style: none;
		width: max-content;
	}
	summary::-webkit-details-marker {
		display: none;
	}
	.act {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 16px;
		margin: 16px 0;
	}
	.act .caption {
		max-width: 40rem;
	}
	ol {
		margin: 0 0 16px;
		padding: 0;
		list-style: none;
		border-top: 1px solid var(--hairline);
	}
	li {
		display: grid;
		gap: 4px;
		padding: 12px 0;
		border-bottom: 1px solid var(--hairline);
		font-size: 0.9375rem;
	}
	.ref {
		overflow-wrap: anywhere;
	}
	.meta {
		display: flex;
		flex-wrap: wrap;
		gap: 4px 16px;
		overflow-wrap: anywhere;
	}
</style>
