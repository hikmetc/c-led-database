import { readZenodo } from '$lib/server/repo';

export const load = () => ({ conceptDoi: readZenodo().concept_doi ?? null });
