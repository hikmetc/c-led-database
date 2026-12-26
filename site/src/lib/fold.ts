/** Spelling folding for the search: accents, case, and British against American spelling. */
const RULES: [RegExp, string][] = [
	[/aem/g, 'em'], //            haemolysis, lipaemia, haemoglobin
	[/oede/g, 'ede'], //          oedema
	[/oest/g, 'est'], //          oestradiol
	[/foet/g, 'fet'], //          foetal
	[/anaesth/g, 'anesth'],
	[/paed/g, 'ped'],
	[/faec/g, 'fec'],
	[/caes/g, 'ces'],
	[/leuco/g, 'leuko'],
	[/sulph/g, 'sulf'],
	[/analys(?=er|ed\b|ing)/g, 'analyz'],
	[/is(?=ation|ed\b|ing\b)/g, 'iz'], // normalised, standardisation
	[/(col|tum|od|behavi|fav)our/g, '$1or'],
	[/(lit|met|tit|cent|fib)re/g, '$1er']
];
const cache = new Map<string, string>();
export function fold(text: string): string {
	let out = cache.get(text);
	if (out === undefined) {
		out = text.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
		for (const [re, to] of RULES) out = out.replace(re, to);
		if (cache.size > 60_000) cache.clear();
		cache.set(text, out);
	}
	return out;
}

/** The words of a query, folded. Punctuation at the ends of a word is not part of it. */
export function queryWords(q: string): string[] {
	const trim = (w: string) => {
		const t = w.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}+)]+$/gu, '');
		return t.includes('(') ? t : t.replace(/[)]+[^\p{L}\p{N}+]*$/u, ''); // a DOI may end in a bracket of its own
	};
	return [...new Set(q.trim().split(/\s+/).map((w) => trim(fold(w))).filter(Boolean))];
}

/** Very short words (K, pH, INR) must stand as a word of their own; longer ones may be part of one. */
export function hasWord(folded: string, word: string): boolean {
	if (word.length > 3) return folded.includes(word);
	let i = folded.indexOf(word);
	while (i >= 0) {
		const before = i === 0 ? '' : folded[i - 1];
		const after = folded[i + word.length] ?? '';
		if (!/[\p{L}\p{N}]/u.test(before) && !/[\p{L}\p{N}]/u.test(after)) return true;
		i = folded.indexOf(word, i + 1);
	}
	return false;
}

/** Every word of the query occurs somewhere in the texts. */
export function matchesAll(texts: (string | null | undefined)[], words: string[]): boolean {
	if (!words.length) return false;
	const folded = texts.filter((t): t is string => typeof t === 'string' && t !== '').map(fold);
	return words.every((w) => folded.some((t) => hasWord(t, w)));
}
