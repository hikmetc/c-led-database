import { marked, type Token, type Tokens } from 'marked';

/**
 * CHANGELOG.md holds everything in one file. An entry about a tool of the maintainers opens with
 * the name of that tool and a colon; it says nothing about the data or this site, so the public
 * page leaves it out. Every other entry is shown.
 */
const TOOLS = /^\s*(?:\*\*)?(?:Manager(?: and importer)?|Sessions?|Importer|Tools?|`(?:manager\/|scripts\/(?:import_archive|screen_table))[^`]*`)(?:\*\*)?(?:\s*[:(]|\s+-\s|\s+`)/i;
export const isToolEntry = (text: string) => TOOLS.test(text);

/** The public part of the changelog as HTML, and how many entries were left out. */
export function publicChangelog(md: string): { html: string; hidden: number } {
	const tokens = marked.lexer(md.replace(/^# .*\n/, ''), { gfm: true });
	let hidden = 0;
	const kept: Token[] = [];
	for (const t of tokens) {
		if (t.type !== 'list') {
			kept.push(t);
			continue;
		}
		const list = t as Tokens.List;
		const items = list.items.filter((i) => !isToolEntry(i.text));
		hidden += list.items.length - items.length;
		if (items.length) kept.push({ ...list, items });
	}
	// a heading whose entries are all left out goes too; a version heading stays
	const out = kept.filter((t, i) => {
		if (t.type !== 'heading' || (t as Tokens.Heading).depth < 3) return true;
		const next = kept.slice(i + 1).find((x) => x.type !== 'space');
		return !!next && !(next.type === 'heading' && (next as Tokens.Heading).depth <= (t as Tokens.Heading).depth);
	});
	return { html: marked.parser(out), hidden };
}
