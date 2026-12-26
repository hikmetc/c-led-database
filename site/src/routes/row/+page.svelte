<script lang="ts">
	import { onMount } from 'svelte';
	import { base } from '$app/paths';
	import { afterNavigate, goto } from '$app/navigation';
	import { rowHref } from '$lib/permalink';
	import RowView from '$lib/components/RowView.svelte';
	import StateBlock from '$lib/components/StateBlock.svelte';

	// The page is one file for every row; which row is meant stands in the address.
	let id = $state<string | null>(null);
	const read = () => (id = (new URL(location.href).searchParams.get('id') ?? '').trim());
	onMount(read);
	afterNavigate(read);
	let typed = $state('');
</script>

<svelte:head>
	<title>{id ? `${id} · ` : 'Evidence row · '}EFLM Laboratory Error Database</title>
	<meta name="description" content="One evidence row of the EFLM Laboratory Error Database, with every source column and its reference." />
</svelte:head>
<div class="wrap page">
	{#if id === null}
		<h1 class="visually-hidden">Evidence row</h1>
		<StateBlock kind="loading" message="Loading the evidence row" height={420} />
		<noscript><p>The rows are read by a script in your browser. Without it, use the evidence tables in the repository or the <a href="{base}/downloads/">downloads</a>.</p></noscript>
	{:else if id === ''}
		<h1>Evidence row</h1>
		<form onsubmit={(e) => { e.preventDefault(); if (typed.trim()) void goto(rowHref(typed.trim())); }}>
			<label for="row-id-input">Identifier of the row</label>
			<input id="row-id-input" bind:value={typed} autocomplete="off" spellcheck="false" />
			<button class="btn primary" type="submit">Open</button>
		</form>
		<p class="caption">The identifier stands under the title of every evidence row and in the first column of a downloaded CSV file.</p>
	{:else}
		{#key id}<RowView rowId={id} />{/key}
	{/if}
</div>

<style>
	.page {
		padding-top: clamp(40px, 6vw, 72px);
		padding-bottom: var(--section);
		max-width: 880px;
	}
	form {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 12px;
		margin: 24px 0 12px;
	}
	input {
		flex: 1 1 260px;
		height: 38px;
		padding: 0 12px;
		border: 1px solid var(--control);
		border-radius: 9px;
		background: var(--bg);
	}
</style>
