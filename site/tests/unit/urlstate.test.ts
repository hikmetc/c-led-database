import { conceptPath } from '../../src/lib/conceptpath.js';
import { describe, expect, it } from 'vitest';
import { activeFilterCount, decodeState, defaultState, encodeState, type ViewState } from '../../src/lib/urlstate';
import { applyFilters, facetCounts } from '../../src/lib/data/filter';
import { humanize, pct, toCsv, isNotReported } from '../../src/lib/format';
import { highlightParts } from '../../src/lib/search';

describe('URL state', () => {
	it('round-trips a full state', () => {
		const state: ViewState = {
			aps: 5,
			apsKind: null,
			apsUnit: null,
			scale: 'linear',
			filters: { ...defaultState().filters, interferent: ['tn.hemolysis', 'tn.biotin'], concept: ['hemolysis'], platform: ['Roche Elecsys Troponin T Gen 5 STAT (sandwich)'], analyzer: ["MDA 180 (bioMérieux, Marcy l'Etoile, France)"], sample: ['Serum & plasma = 50%'], direction: ['up', 'not_reported'], ref: ['doi'] }
		};
		const qs = encodeState(state).toString();
		expect(decodeState(new URLSearchParams(qs))).toEqual(state);
	});
	it('the default state is an empty query string', () => {
		expect(encodeState(defaultState()).toString()).toBe('');
		expect(decodeState(new URLSearchParams(''))).toEqual(defaultState());
	});
	it('writes ?aps=5 for a custom APS and nothing for the default', () => {
		expect(encodeState({ ...defaultState(), aps: 5 }).toString()).toBe('aps=5');
		expect(encodeState({ ...defaultState(), aps: 0.4 }).toString()).toBe('aps=0.4');
	});
	it('ignores unusable values and keeps unrelated parameters', () => {
		const s = decodeState(new URLSearchParams('aps=abc&scale=weird&direction=&direction=up&direction=up'));
		expect(s.aps).toBeNull();
		expect(s.scale).toBe('symlog');
		expect(s.filters.direction).toEqual(['up']);
		const out = encodeState({ ...defaultState(), aps: 2 }, new URLSearchParams('utm=x&aps=9'));
		expect(out.get('utm')).toBe('x');
		expect(out.getAll('aps')).toEqual(['2']);
	});
	it('counts active filters', () => {
		expect(activeFilterCount(decodeState(new URLSearchParams('direction=up&ref=doi&ref=pmid')).filters)).toBe(3);
	});
});

describe('filters', () => {
	const rows = [
		{ row_id: 'a.t.0001', interferent_id: 'a.x', concept: 'hemolysis', platform: "O'Neil; 100%", analyzer: 'A1', sample_type: 'Serum', direction: 'up', reference_status: 'doi' },
		{ row_id: 'a.t.0002', interferent_id: 'a.x', concept: 'hemolysis', platform: 'P2', analyzer: 'A1', sample_type: 'Plasma', direction: 'down', reference_status: 'pmid' },
		{ row_id: 'a.t.0003', interferent_id: 'a.y', concept: 'lipemia', platform: 'P2', analyzer: null, sample_type: 'Serum', direction: 'none', reference_status: 'doi' }
	];
	it('combines filters with AND and the values of one filter with OR', () => {
		const f = decodeState(new URLSearchParams('direction=up&direction=down&ref=doi')).filters;
		expect(applyFilters(rows, f).map((r) => r.row_id)).toEqual(['a.t.0001']);
		expect(applyFilters(rows, defaultState().filters)).toBe(rows);
		expect(applyFilters(rows, defaultState().filters, { interferent_id: 'a.y' }).map((r) => r.row_id)).toEqual(['a.t.0003']);
	});
	it('matches values exactly, whatever characters they hold', () => {
		const f = decodeState(new URLSearchParams({ platform: "O'Neil; 100%" })).filters;
		expect(applyFilters(rows, f).length).toBe(1);
		expect(applyFilters(rows, decodeState(new URLSearchParams({ platform: 'P' })).filters).length).toBe(0);
	});
	it('counts facet values and skips nulls', () => {
		const c = facetCounts(rows);
		expect(c.direction).toEqual([{ value: 'down', n: 1 }, { value: 'none', n: 1 }, { value: 'up', n: 1 }]);
		expect(c.platform[0]).toEqual({ value: 'P2', n: 2 });
		expect(c.analyzer).toEqual([{ value: 'A1', n: 2 }]);
	});
	it('filters by the appraisal fields and by derived notes; one row may carry several notes', () => {
		const noted = [
			{ ...rows[0], design_appropriate: 'Appropriate', sign_conflict: true, also_listed_under: 'a.y', reference_origin: 'corrected' },
			{ ...rows[1], design_appropriate: 'Not appropriate', sign_conflict: false, also_listed_under: null, change_in_words: true }
		];
		const by = (q: string) => applyFilters(noted, decodeState(new URLSearchParams(q)).filters).map((r) => r.row_id);
		expect(by('design=Appropriate')).toEqual(['a.t.0001']);
		expect(by('note=sign_conflict&note=in_words')).toEqual(['a.t.0001', 'a.t.0002']);
		expect(by('note=corrected&design=Not appropriate')).toEqual([]);
		expect(facetCounts(noted).note).toEqual([
			{ value: 'also_listed', n: 1 }, { value: 'corrected', n: 1 }, { value: 'in_words', n: 1 }, { value: 'sign_conflict', n: 1 }
		]);
	});
});

describe('formatting', () => {
	it('shows a missing percent change as "Not reported", never as zero', () => {
		expect(pct(null)).toBe('Not reported');
		expect(pct(undefined)).toBe('Not reported');
		expect(pct(NaN)).toBe('Not reported');
		expect(pct(0)).toBe('0 %');
		expect(pct(14100)).toBe('+14,100 %');
		expect(pct(-9.4)).toBe('−9.4 %');
	});
	it('recognises the phrases sources use for a missing value', () => {
		expect(isNotReported('not reported in the information source')).toBe(true);
		expect(isNotReported(null)).toBe(true);
		expect(isNotReported('0')).toBe(false);
	});
	it('humanises concept ids by rule, not by vocabulary', () => {
		expect(humanize('hemolysis')).toBe('Hemolysis');
		expect(humanize('iv_fluid_contamination')).toBe('IV fluid contamination');
		expect(humanize('vitamin_b12')).toBe('Vitamin B12');
	});
	it('writes RFC 4180 CSV', () => {
		expect(toCsv(['a', 'b'], [{ a: 'x,y', b: 'say "hi"' }, { a: null, b: 0 }])).toBe('a,b\r\n"x,y","say ""hi"""\r\n,0\r\n');
	});
	it('splits text around matches for highlighting', () => {
		expect(highlightParts('Hemolysis (hemoglobin)', 'hemo')).toEqual([
			{ text: 'Hemo', hit: true }, { text: 'lysis (', hit: false }, { text: 'hemo', hit: true }, { text: 'globin)', hit: false }
		]);
		expect(highlightParts('abc', '')).toEqual([{ text: 'abc', hit: false }]);
		// every word of the query, and a word written in the other spelling as a whole
		expect(highlightParts('Haemolysis on troponin T', 'hemolysis troponin').filter((p) => p.hit).map((p) => p.text)).toEqual(['Haemolysis', 'troponin']);
	});
});

describe('URL state of an absolute APS', () => {
	it('writes the kind and the unit beside the value, and reads them back', () => {
		const state: ViewState = { ...defaultState(), aps: 0.03, apsKind: 'absolute', apsUnit: 'pH' };
		const qs = encodeState(state).toString();
		expect(qs).toBe('aps=0.03&apsin=abs&apsunit=pH');
		expect(decodeState(new URLSearchParams(qs))).toEqual(state);
	});
	it('a percentage writes neither, and an unknown kind is read as a percentage', () => {
		expect(encodeState({ ...defaultState(), aps: 2 }).toString()).toBe('aps=2');
		const s = decodeState(new URLSearchParams('aps=2&apsin=weird&apsunit=pH'));
		expect(s.apsKind).toBe(null);
		expect(s.apsUnit).toBe(null);
	});
	it('an absolute APS with no value yet is kept, so the choice survives a reload', () => {
		const state: ViewState = { ...defaultState(), apsKind: 'absolute', apsUnit: 'mmHg' };
		expect(decodeState(encodeState(state))).toEqual(state);
	});
});

describe('the address of a concept', () => {
	it('is the concept itself wherever that is possible, so no address changes', () => {
		for (const c of ['hemolysis', 'vitamin_b12', 'Venous stasis', 'low sample volume', 'Delayed sample processing and room-temperature storage']) expect(conceptPath(c)).toBe(c);
	});
	it('is one path segment for any name', () => {
		expect(conceptPath('Hematocrit / hemoglobin concentration')).toBe('hematocrit_hemoglobin_concentration');
		expect(conceptPath('50 % dilution?')).toBe('50_dilution');
		expect(conceptPath('..')).toBe('concept');
		expect(conceptPath('Ünal effect')).toBe('unal_effect');
	});
});
