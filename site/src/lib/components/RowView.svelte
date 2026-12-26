<script lang="ts">
	import { base } from '$app/paths';
	import { conceptPath } from '$lib/conceptpath.js';
	import { getSite } from '$lib/context';
	import { rowDetail, type RowDetail } from '$lib/data/queries';
	import { defaultSpec, judgeRow, percentSpec, sameSpec, standardChange, type ApsSpec } from '$lib/aps';
	import { analyteIdOfRow } from '$lib/rowid';
	import { rowHref } from '$lib/permalink';
	import { reportUrl } from '$lib/report';
	import { citationText } from '$lib/reference';
	import { CONFLICT_LONG, CONFLICT_SHORT, IN_WORDS } from '$lib/evidence';
	import { PUBLIC_SITE_URL, REPO_URL } from '$lib/env';
	import * as f from '$lib/format';
	import StateBlock from './StateBlock.svelte';

	let { rowId, spec, heading = 'h1' }: { rowId: string; spec?: ApsSpec; heading?: 'h1' | 'h2' } = $props();
	const site = getSite();
	let result = $state<RowDetail | null>(null);
	let status = $state<'loading' | 'ready' | 'missing' | 'error'>('loading');
	let error = $state('');
	let copied = $state('');
	let attempt = $state(0);

	$effect(() => {
		const id = rowId;
		void attempt;
		const manifest = site.data.manifest;
		if (!manifest) return;
		status = 'loading';
		let cancelled = false;
		rowDetail(manifest, id)
			.then((r) => {
				if (cancelled) return;
				result = r;
				status = r ? 'ready' : 'missing';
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

	const analyte = $derived(site.index?.analyteById.get(analyteIdOfRow(rowId) ?? '') ?? null);
	const slim = $derived(result?.slim ?? null);
	const detail = $derived(result?.detail ?? null);
	const interferent = $derived(slim ? site.index?.interferentById.get(String(slim.interferent_id)) : null);
	const pctChange = $derived(typeof slim?.pct_change === 'number' ? (slim.pct_change as number) : null);
	const defaultAps = $derived(typeof slim?.aps_percent === 'number' ? (slim.aps_percent as number) : (analyte?.aps_percent ?? NaN));
	const absChange = $derived(typeof slim?.abs_change === 'number' ? (slim.abs_change as number) : null);
	const absUnit = $derived(slim?.abs_unit ? String(slim.abs_unit) : null);
	const fallback = $derived<ApsSpec>(analyte ? defaultSpec(analyte) : percentSpec(defaultAps));
	const active = $derived<ApsSpec>(spec ?? fallback);
	const isCustom = $derived(!!spec && !sameSpec(spec, fallback));
	const std = $derived(standardChange({ pct_change: pctChange, abs_change: slim?.abs_change as number | null | undefined, abs_unit: slim?.abs_unit as string | null | undefined, abs_change_std: slim?.abs_change_std as number | null | undefined, abs_unit_std: slim?.abs_unit_std as string | null | undefined }));
	const converted = $derived(std.value !== null && absUnit !== null && std.unit !== absUnit);
	const verdict = $derived(judgeRow({ pct_change: pctChange, abs_change: slim?.abs_change as number | null | undefined, abs_unit: slim?.abs_unit as string | null | undefined, abs_change_std: slim?.abs_change_std as number | null | undefined, abs_unit_std: slim?.abs_unit_std as string | null | undefined }, active));
	const doi = $derived(slim?.doi ? String(slim.doi) : null);
	const pmid = $derived(slim?.pmid ? String(slim.pmid) : null);
	const permalink = $derived(rowHref(rowId));
	const conflict = $derived(slim?.sign_conflict === true);
	const inWords = $derived(pctChange === null && absChange === null && slim?.change_in_words === true);
	const variant = $derived(analyte?.variant_label && slim?.measurand_variant ? f.variantLabel(String(slim.measurand_variant)) : null);
	const list = (v: unknown) => (typeof v === 'string' && v ? v.split('; ') : []);
	const repeats = $derived(list(detail?.also_listed_rows));
	const repeatCauses = $derived(list(slim?.also_listed_under).map((id) => site.index?.interferentById.get(id)).filter((i) => !!i));
	const REPEATS_SHOWN = 6;
	const origin = $derived(slim?.reference_origin as string | undefined);
	const printedDoi = $derived(detail?.doi_printed ? String(detail.doi_printed) : null);
	const identifierNote = $derived(detail?.identifier_note ? String(detail.identifier_note) : '');
	let defined = $state<string | null>(null);
	/** Absolute address of the row, for a citation or a report; the browser's own where no site address is set. */
	const absolute = () => (PUBLIC_SITE_URL ? new URL(PUBLIC_SITE_URL).origin : location.origin) + new URL(permalink, location.href).pathname + new URL(permalink, location.href).search;
	const report = $derived(REPO_URL && status === 'ready' ? reportUrl(REPO_URL, rowId, absolute(), site.data.manifest?.data_version ?? null) : null);

	function citation(): string {
		if (!detail) return '';
		const ref = [detail.full_reference_from_pdf, detail.reference_full_resolved, detail.citation].find((v) => !f.isNotReported(v));
		return citationText({ reference: ref ? String(ref) : null, doi, pmid, printed: [printedDoi] });
	}
	async function copy(what: 'citation' | 'permalink') {
		const text = what === 'citation' ? citation() : absolute();
		try {
			await navigator.clipboard.writeText(text);
			copied = what === 'citation' ? 'Citation copied' : 'Link copied';
		} catch {
			copied = 'Copying is not available in this browser';
		}
		setTimeout(() => (copied = ''), 2500);
	}
</script>

<article class="row" data-testid="row-view">
	<p class="eyebrow">Evidence row</p>
	<svelte:element this={heading} class="title">
		{interferent?.interferent_canonical ?? 'Evidence row'}
		{#if analyte}<span class="on">on {analyte.component}</span>{/if}
	</svelte:element>
	<p class="mono id" data-testid="row-id">{rowId}</p>

	{#if !site.data.manifest}
		<StateBlock kind="error" message="The data manifest could not be read." />
	{:else if status === 'loading'}
		<StateBlock kind="loading" message="Loading the evidence row" height={420} />
	{:else if status === 'error'}
		<StateBlock kind="error" message={error} onretry={() => (attempt += 1)} />
	{:else if status === 'missing'}
		<StateBlock kind="empty" message="No evidence row has this identifier. Row identifiers are permanent and are never used again: if this one existed, its row has been removed from the database." />
	{:else if detail}
		<div class="facts fade-in">
			{#if pctChange !== null || absChange === null}
				<div>
					<span class="caption">Change</span>
					<strong class:muted={pctChange === null} class:long={inWords} data-testid="change">{inWords ? IN_WORDS.replace('see the row', 'see below') : f.pct(pctChange)}</strong>
				</div>
			{/if}
			{#if absChange !== null}
				<div>
					<span class="caption">Absolute change</span>
					<strong data-testid="abs-change">{converted ? f.absChange(std.value, std.unit) : f.absChange(absChange, absUnit)}</strong>
					{#if converted}<span class="caption" data-testid="abs-source">In the source: {f.absChange(absChange, absUnit)}, converted to {std.unit}.</span>
					{:else if !absUnit}<span class="caption">The unit is not recognised, so this value is not used with an absolute APS.</span>
					{:else if std.value === null}<span class="caption">This unit cannot be converted to the analyte's reporting unit, so the value is not used with an absolute APS.</span>{/if}
				</div>
			{/if}
			<div>
				<span class="caption">Direction</span>
				<strong>{f.directionLabel(slim?.direction as string)}</strong>
				{#if conflict}<span class="caption">{CONFLICT_SHORT}, see the note.</span>{/if}
			</div>
			{#if variant}
				<div>
					<span class="caption">{analyte?.variant_label}</span>
					<strong class:muted={variant === 'Not specified'} class="long" data-testid="variant">{variant}</strong>
				</div>
			{/if}
			<div>
				<span class="caption">Against APS {active.kind === 'absolute' || Number.isFinite(active.value) ? f.apsSpec(active) : ''}{isCustom ? ' (custom)' : ''}</span>
				{#if verdict === 'not_computable'}
					<strong class="muted">Not computable</strong>
					<span class="caption">{active.kind === 'absolute' ? (Number.isFinite(active.value) ? `This row reports no absolute change that can be expressed in ${active.unit ?? 'the unit of the APS'}, so it cannot be judged against an absolute APS.` : 'No absolute APS has been entered.') : 'No numeric percent change is reported, so this row cannot be judged against the APS.'}</span>
				{:else}
					<strong class:ex={verdict === 'exceeds'}>{verdict === 'exceeds' ? '◆ Exceeds' : '○ Within'}</strong>
				{/if}
			</div>
		</div>

		{#if conflict || repeats.length || origin === 'corrected' || origin === 'enriched'}
			<ul class="notes" data-testid="row-notes">
				{#if conflict}<li><strong>{CONFLICT_SHORT}.</strong> {CONFLICT_LONG} This row is left out of direction counts and signed summaries.</li>{/if}
				{#if repeats.length}
					<li>
						<strong>Possible repeat.</strong> The same numbers from the same source also stand under
						{#each repeatCauses as i, n (i.interferent_id)}{n ? ', ' : ''}<a href="{base}/interferent/{i.interferent_id}/">{i.interferent_canonical}</a>{/each}{repeatCauses.length ? '' : 'another table'}:
						{#each repeats.slice(0, REPEATS_SHOWN) as id, n (id)}{n ? ', ' : ''}<a class="mono rid" href={rowHref(id)}>{id}</a>{/each}{repeats.length > REPEATS_SHOWN ? ` and ${f.int(repeats.length - REPEATS_SHOWN)} more` : ''}.
						It may be one measurement recorded twice; both rows are kept and counted.
					</li>
				{/if}
				{#if origin === 'corrected'}
					<li><strong>Identifier corrected.</strong> {printedDoi && printedDoi !== doi ? `The source table holds the DOI ${printedDoi}; the registered one, ${doi}, is used for the link and the citation.` : 'The identifier used for the link is not the one read from the source table.'} {identifierNote}</li>
				{:else if origin === 'enriched'}
					<li><strong>Identifier added.</strong> The source table holds none; it was recovered from outside it. {identifierNote}</li>
				{/if}
			</ul>
		{/if}

		<div class="actions">
			{#if doi}<a class="btn" href={f.doiUrl(doi)} rel="noopener" data-testid="doi-link">DOI <span class="mono">{doi}</span></a>{/if}
			{#if pmid}<a class="btn" href={f.pmidUrl(pmid)} rel="noopener" data-testid="pmid-link">PubMed <span class="mono">{pmid}</span></a>{/if}
			{#if !doi && !pmid}<span class="caption">No DOI or PubMed ID is recorded for this source; see the full reference below.</span>{/if}
			<button class="btn" type="button" onclick={() => copy('citation')}>Copy citation</button>
			<button class="btn" type="button" onclick={() => copy('permalink')}>Copy permalink</button>
			<span class="caption" role="status" aria-live="polite">{copied}</span>
		</div>
		<p class="caption links">
			{#if analyte}<a href="{base}/analyte/{analyte.analyte_id}/">{analyte.component}</a>{/if}
			{#if interferent} · <a href="{base}/interferent/{interferent.interferent_id}/">{interferent.interferent_canonical}</a> · <a href="{base}/concept/{conceptPath(interferent.concept)}/">{f.humanize(interferent.concept)} across analytes</a>{/if}
			{#if heading === 'h2'} · <a href={permalink}>Open as a page</a>{/if}
			{#if report} · <a href={report} rel="noopener" target="_blank" data-testid="report-link">Report a problem with this row</a> (opens a GitHub form; nothing is sent until you submit it){/if}
		</p>

		<svelte:element this={heading === 'h1' ? 'h2' : 'h3'} class="sub h3">Source columns, verbatim</svelte:element>
		<dl>
			{#each site.data.dictionary as d (d.parquet_column)}
				{@const v = detail[d.parquet_column]}
				{@const shown = defined === d.parquet_column}
				<div>
					<dt><button type="button" aria-expanded={shown} aria-controls={shown ? `def-${d.parquet_column}` : undefined} title={d.definition} onclick={() => (defined = shown ? null : d.parquet_column)}>{d.column}</button></dt>
					{#if shown}<dd class="def" id="def-{d.parquet_column}">{d.definition}</dd>{/if}
					<dd class:muted={f.isNotReported(v)}>{v === null || v === undefined || v === '' ? 'not reported in the information source' : v}</dd>
				</div>
			{/each}
			{#if !f.isNotReported(detail.reference_full_resolved) && detail.reference_full_resolved !== detail.full_reference_from_pdf}
				<div>
					<dt title="Full reference used by the build when the source table does not carry one.">Full reference (resolved by the build)</dt>
					<dd>{detail.reference_full_resolved}</dd>
				</div>
			{/if}
		</dl>
		{#if slim}
			<p class="caption">
				Select a column name for its definition. Source table <span class="mono">{slim.source_file}</span>, row {slim.source_row}. Reference status: {f.refStatusLabel(slim.reference_status as string)}{origin === 'enriched' ? ' (identifier recovered outside the source table)' : origin === 'corrected' ? ' (identifier corrected)' : ''}.
			</p>
		{/if}
	{/if}
</article>

<style>
	.title {
		font-size: clamp(1.5rem, 1.3rem + 1vw, 2rem);
		margin-bottom: 8px;
	}
	.on {
		color: var(--text-2);
		font-weight: 400;
	}
	.id {
		color: var(--text-2);
		overflow-wrap: anywhere;
		margin-bottom: 24px;
	}
	.facts {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
		gap: 16px;
		padding: 20px;
		background: var(--bg-2);
		border-radius: var(--radius);
		margin-bottom: 20px;
	}
	.facts div {
		display: grid;
		gap: 2px;
	}
	.facts strong {
		font-size: 1.3125rem;
		font-weight: 600;
	}
	.facts strong.long {
		font-size: 1.0625rem;
		line-height: 1.3;
	}
	.ex {
		color: var(--exceeds-text);
	}
	.notes {
		list-style: none;
		margin: 0 0 20px;
		padding: 0;
		display: grid;
		gap: 10px;
	}
	.notes li {
		padding: 12px 16px;
		border: 1px solid var(--control);
		border-radius: 12px;
		font-size: 0.9375rem;
		overflow-wrap: anywhere;
	}
	.rid {
		font-size: 0.8125rem;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
		margin-bottom: 12px;
	}
	/* a long DOI breaks inside its button instead of widening the page */
	.actions .btn {
		max-width: 100%;
		height: auto;
		min-height: 36px;
		white-space: normal;
		text-align: left;
	}
	.row .mono {
		overflow-wrap: anywhere; /* identifiers and file names have no place to break */
	}
	.links {
		margin-bottom: 28px;
	}
	.sub {
		margin-bottom: 8px;
	}
	dl {
		margin: 0 0 16px;
	}
	dl > div {
		display: grid;
		grid-template-columns: minmax(140px, 220px) 1fr;
		gap: 4px 20px;
		padding: 10px 0;
		border-top: 1px solid var(--hairline);
		font-size: 0.9375rem;
	}
	dt {
		color: var(--text-2);
	}
	dt button {
		border: 0;
		border-bottom: 1px dotted var(--control);
		background: none;
		padding: 0;
		color: inherit;
		font: inherit;
		text-align: left;
		cursor: help;
	}
	dd.def {
		grid-column: 1 / -1;
		order: 3;
		padding: 8px 12px;
		border-radius: 8px;
		background: var(--bg-2);
		font-size: 0.875rem;
		color: var(--text-2);
	}
	dd {
		margin: 0;
		overflow-wrap: anywhere;
		white-space: pre-wrap;
	}
	@media (max-width: 560px) {
		dl > div {
			grid-template-columns: 1fr;
		}
	}
</style>
