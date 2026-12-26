import type { Manifest } from './types';
import type { AnalyteView } from './site';
import { PUBLIC_SITE_URL, REPO_URL, SITE_NAME, SITE_STAGE } from './env';
import * as f from './format';

/**
 * schema.org Dataset for the whole database, or for one analyte as a part of it. Only what the
 * data and the deployment settings say; people, licence and funding are not stated because the
 * repository does not state them. Null without a public address (a local build).
 */
export function datasetJsonLd(manifest: Manifest | null, about: { analytes?: AnalyteView[]; analyte?: AnalyteView; conceptDoi?: string | null }, site = PUBLIC_SITE_URL, repo = REPO_URL): object | null {
	if (!manifest || !site) return null;
	const v = manifest.data_version;
	const file = (path: string, name: string) => ({ '@type': 'DataDownload', name, encodingFormat: 'application/vnd.apache.parquet', contentUrl: `${site}/data/${path}` });
	const common = {
		'@context': 'https://schema.org',
		'@type': 'Dataset',
		...(v?.date ? { dateModified: v.date } : {}),
		...(v?.commit ? { version: v.commit.slice(0, 7) } : {}),
		inLanguage: 'en'
	};
	const whole = { '@type': 'Dataset', name: SITE_NAME, url: `${site}/` };
	if (about.analyte) {
		const a = about.analyte;
		const slim = manifest.files.slim[a.analyte_id];
		const detail = manifest.files.detail[a.analyte_id];
		return {
			...common,
			name: `Interference evidence for ${a.component} in ${a.system}`,
			description: `${f.int(a.rows)} evidence rows on analytical interference and pre-analytical error in the measurement of ${a.component} (${a.system}), across ${f.int(a.interferents.length)} causes, each with its published source.`,
			url: `${site}/analyte/${a.analyte_id}/`,
			isPartOf: { ...whole, description: `Evidence on how interferents change clinical laboratory measurements, each row with its published source (${SITE_STAGE}).` },
			variableMeasured: a.component,
			distribution: [file(slim.path, 'Normalised fields'), file(detail.path, 'Every source column, verbatim')]
		};
	}
	return {
		...common,
		name: SITE_NAME,
		alternateName: `${SITE_NAME} (${SITE_STAGE})`,
		description: `${f.int(manifest.row_count)} evidence rows on analytical interference and pre-analytical error in clinical laboratory measurements: how an interferent changes the measured value of an analyte. Every row gives its published source by citation, DOI or PubMed ID.`,
		url: `${site}/`,
		...(about.conceptDoi ? { identifier: f.doiUrl(about.conceptDoi) } : {}),
		...(repo ? { sameAs: repo } : {}),
		variableMeasured: (about.analytes ?? []).map((a) => a.component),
		distribution: [file(manifest.files.slim_all.path, 'All analytes, normalised fields')]
	};
}
