import type { DataVersion } from './types';

/** Address of a new GitHub issue with the row filled in. The reader writes and submits it there. */
export function reportUrl(repo: string, rowId: string, address: string, data: DataVersion | null): string {
	const body = [
		`Row: ${rowId}`,
		`Page: ${address}`,
		...(data?.date ? [`Data: ${data.date}${data.commit ? `, commit ${data.commit.slice(0, 7)}` : ''}`] : []),
		'',
		'What is wrong (which column, what the source says, where in the source):',
		''
	].join('\n');
	const q = new URLSearchParams({ title: `Problem with evidence row ${rowId}`, body });
	return `${repo.replace(/\/$/, '')}/issues/new?${q}`;
}
