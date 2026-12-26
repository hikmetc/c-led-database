import fs from 'node:fs';
import path from 'node:path';

/** Files of the repository that are read while the pages are built; none of this reaches the browser. */
const repo = (...p: string[]) => path.resolve(process.cwd(), '..', ...p);
export const readChangelog = () => fs.readFileSync(repo('CHANGELOG.md'), 'utf8');

/** DOIs issued by Zenodo for archived releases; the file is absent until one exists. */
export interface Zenodo {
	concept_doi?: string;
	versions?: Record<string, string>;
}
export function readZenodo(): Zenodo {
	const file = repo('meta', 'zenodo.json');
	return fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : {};
}
