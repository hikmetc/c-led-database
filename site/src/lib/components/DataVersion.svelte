<script lang="ts">
	import { getSite } from '$lib/context';
	import { REPO_URL } from '$lib/env';
	import * as f from '$lib/format';

	/** Which state of the data is shown: the date of the last commit that changed it, that commit, and the rows. */
	let { rows = true }: { rows?: boolean } = $props();
	const site = getSite();
	const v = $derived(site.data.manifest?.data_version ?? null);
	const short = $derived(v?.commit?.slice(0, 7) ?? '');
</script>

<span data-testid="data-version">{#if v?.date && v.commit}Data of {f.date(v.date)} (commit {#if REPO_URL}<a href="{REPO_URL}/commit/{v.commit}" rel="noopener" class="mono">{short}</a>{:else}<span class="mono">{short}</span>{/if}{v.uncommitted ? ', with changes that are not committed' : ''}){:else}Data date not recorded in this build{/if}{#if rows && site.data.manifest}, {f.int(site.data.manifest.row_count)} rows{/if}</span>
