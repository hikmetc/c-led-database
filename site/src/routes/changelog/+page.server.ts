import { readChangelog } from '$lib/server/repo';
import { publicChangelog } from '$lib/server/changelog';

// Rendered at build time from the repository's CHANGELOG.md; no Markdown code reaches the browser.
export const load = () => publicChangelog(readChangelog());
