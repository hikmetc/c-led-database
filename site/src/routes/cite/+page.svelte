<script lang="ts">
	import { base } from '$app/paths';
	import { PUBLIC_SITE_URL, REPO_URL } from '$lib/env';
	import { doiUrl } from '$lib/format';
	import DataVersion from '$lib/components/DataVersion.svelte';
	import Seo from '$lib/components/Seo.svelte';
	let { data } = $props();
</script>

<Seo title="How to cite" description="How to cite the EFLM Laboratory Error Database and the sources of its evidence rows." />
<div class="wrap page prose">
	<p class="eyebrow">Citation</p>
	<h1>How to cite</h1>

	<h2>What this website shows</h2>
	<p>The website always shows the current state of the data, which changes between releases. It is identified by the date and the commit of the last change to the data: <DataVersion />.</p>

	{#if data.conceptDoi}
		<h2>Archived releases</h2>
		<p>Releases of the database are archived on Zenodo. An archived release does not change; the data on this website can be newer than the latest one.</p>
		<ul>
			<li>All versions (always resolves to the latest archived one): <a href={doiUrl(data.conceptDoi)} rel="noopener" data-testid="concept-doi">{doiUrl(data.conceptDoi)}</a></li>
			{#each data.versions as v (v.version)}<li>Version {v.version}: <a href={doiUrl(v.doi)} rel="noopener">{doiUrl(v.doi)}</a></li>{/each}
		</ul>
		<p>If you used an archived release, cite its own DOI. If you used this website, give the date and the commit above, because the state you saw may not be in any release. Use the all-versions DOI to refer to the database in general.</p>
	{/if}

	<div class="todo">
		<strong>TODO.</strong> A formal citation for the database (authors, title, year) has not been provided yet. This page will carry it once it exists.{#if !data.conceptDoi} No DOI has been assigned to the database.{/if}
	</div>

	<h2>Until then</h2>
	<p>Refer to the database by its name, the state of the data and where you obtained it:</p>
	<ul>
		<li>Name: EFLM Laboratory Error Database - Beta version</li>
		<li>State of the data: <DataVersion />; see the <a href="{base}/changelog/">changelog</a></li>
		{#if data.conceptDoi}<li>DOI (all versions): {data.conceptDoi}</li>{/if}
		{#if PUBLIC_SITE_URL}<li>Website: <a href="{PUBLIC_SITE_URL}/">{PUBLIC_SITE_URL}/</a></li>{/if}
		{#if REPO_URL}<li>Repository: <a href={REPO_URL} rel="noopener">{REPO_URL}</a></li>{/if}
		<li>The date you accessed it</li>
	</ul>

	<h2>Cite the original studies</h2>
	<p>
		Every evidence row comes from a published source. When you rely on a specific result, cite that source as well: each row carries its citation, and a DOI or PubMed ID where one is recorded. Open a row and use <em>Copy citation</em>, or <em>Copy permalink</em> to point to the exact row. The Sources block of an analyte, interferent or concept page lists all its publications and exports them for a reference manager.
	</p>
</div>

<style>
	.page {
		padding-top: clamp(40px, 6vw, 72px);
		padding-bottom: var(--section);
	}
</style>
