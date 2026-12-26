<script lang="ts">
	import { REPO_URL } from '$lib/env';
	import Seo from '$lib/components/Seo.svelte';
	let { data } = $props();
</script>

<Seo title="Changelog" description="What changed in each version of the EFLM Laboratory Error Database, and why." />
<div class="wrap page prose">
	<p class="eyebrow">Versions</p>
	<h1>Changelog</h1>
	<p class="lede top">Changes to the data and to this website. What stands under "Unreleased" is already on this site but not yet in an archived release.</p>
	{#if data.hidden}<p class="caption">{data.hidden} entries about the maintainers' own tools are left out; they are in the {#if REPO_URL}<a href="{REPO_URL}/blob/main/CHANGELOG.md" rel="noopener">full changelog</a>{:else}full changelog in the repository{/if}.</p>{/if}
	<!-- eslint-disable-next-line svelte/no-at-html-tags -- built from the repository's own CHANGELOG.md -->
	{@html data.html}
</div>

<style>
	.top {
		margin-top: 16px;
	}
	.page {
		padding-top: clamp(40px, 6vw, 72px);
		padding-bottom: var(--section);
	}
</style>
