<script lang="ts">
	/** The page at the address of a concept that was merged into another one. It leads on by itself,
	    without JavaScript too. */
	let { to, label }: { to: string; label: string } = $props();
</script>

<svelte:head>
	<title>{label} · EFLM Laboratory Error Database</title>
	<meta name="robots" content="noindex" />
	<noscript><meta http-equiv="refresh" content="0; url={to}" /></noscript>
</svelte:head>
<section class="wrap moved">
	<p class="eyebrow">Interference concept</p>
	<h1>Now part of {label}</h1>
	<p class="lede">The causes that were listed here belong to the concept <a href={to}>{label}</a>. No evidence row was removed.</p>
</section>

<style>
	.moved {
		padding-top: clamp(40px, 6vw, 72px);
		padding-bottom: var(--section);
	}
	h1 {
		margin-bottom: 16px;
	}
</style>
