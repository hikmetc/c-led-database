<script lang="ts">
	/** Structured data for dataset search. `<` is escaped, so no text can end the script element. */
	let { value }: { value: object | null } = $props();
	const html = $derived(value ? `<script type="application/ld+json">${JSON.stringify(value).replace(/</g, '\\u003c')}</` + 'script>' : '');
</script>

<svelte:head>
	<!-- eslint-disable-next-line svelte/no-at-html-tags -- built from the data files, with < escaped -->
	{@html html}
</svelte:head>
