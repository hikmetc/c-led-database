import { readZenodo } from '$lib/server/repo';

/** The archived releases, as Zenodo issued DOIs for them. A version without a DOI is not offered as one. */
export const load = () => {
	const z = readZenodo();
	const num = (v: string) => v.split('.').map(Number);
	const versions = Object.entries(z.versions ?? {})
		.map(([version, doi]) => ({ version, doi }))
		.sort((a, b) => {
			const [x, y] = [num(a.version), num(b.version)];
			return y[0] - x[0] || y[1] - x[1] || y[2] - x[2];
		});
	return { conceptDoi: z.concept_doi ?? null, versions };
};
