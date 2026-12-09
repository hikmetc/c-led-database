import { describe, expect, it } from 'vitest';
import { defaultSpec, sameSpec, standardChange, clampAps, cleanAbsolute, judge, judgeRow, measuredValue, percentSpec, resolveAps, sliderMax, summarize, summarizeValues, unitCounts, type ApsSpec } from '../../src/lib/aps';

describe('custom-APS recomputation', () => {
	it('never judges a missing value, and never treats it as zero', () => {
		expect(judge(null, 5)).toBe('not_computable');
		expect(judge(undefined, 5)).toBe('not_computable');
		expect(judge(NaN, 5)).toBe('not_computable');
		expect(judge(0, 5)).toBe('within'); // a real zero is a value
	});
	it('uses the absolute value, so negative changes count', () => {
		expect(judge(-6, 5)).toBe('exceeds');
		expect(judge(-4.9, 5)).toBe('within');
		expect(judge(6, 5)).toBe('exceeds');
	});
	it('is strict: a change exactly equal to the APS does not exceed it', () => {
		expect(judge(5, 5)).toBe('within');
		expect(judge(-5, 5)).toBe('within');
		expect(judge(13.6, 13.6)).toBe('within');
		expect(judge(13.61, 13.6)).toBe('exceeds');
	});
	it('handles extreme values', () => {
		expect(judge(66533.3, 13.6)).toBe('exceeds');
		expect(judge(-3736.4, 1000)).toBe('exceeds');
		expect(judge(Infinity, 5)).toBe('not_computable');
	});
	it('summarises a selection without counting missing values as plottable', () => {
		const s = summarize([{ pct_change: 10 }, { pct_change: -10 }, { pct_change: 1 }, { pct_change: null }, { pct_change: 5 }], 5);
		expect(s).toEqual({ rows: 5, plottable: 4, notPlottable: 1, exceeds: 2, within: 2, share: 0.5 });
		expect(summarize([{ pct_change: null }], 5).share).toBeNull();
	});
	it('changing the APS changes the counts', () => {
		const rows = [1, 3, 7, 20, -40].map((pct_change) => ({ pct_change }));
		expect(summarize(rows, 2).exceeds).toBe(4);
		expect(summarize(rows, 10).exceeds).toBe(2);
		expect(summarize(rows, 50).exceeds).toBe(0);
	});
	it('snaps to 0.1 % steps and keeps within range', () => {
		expect(clampAps(5.04)).toBe(5);
		expect(clampAps(5.05)).toBe(5.1);
		expect(clampAps(0)).toBe(0.1);
		expect(clampAps(1e9)).toBe(1000);
	});
	it('reads ?aps= and falls back to the default for anything unusable', () => {
		expect(resolveAps(null, 3)).toEqual({ value: 3, isDefault: true });
		expect(resolveAps('', 3)).toEqual({ value: 3, isDefault: true });
		expect(resolveAps('abc', 3)).toEqual({ value: 3, isDefault: true });
		expect(resolveAps('-2', 3)).toEqual({ value: 3, isDefault: true });
		expect(resolveAps('5', 3)).toEqual({ value: 5, isDefault: false });
		expect(resolveAps('3', 3)).toEqual({ value: 3, isDefault: true });
	});
	it('derives the slider range from the data', () => {
		expect(sliderMax(0.4, [1, 2, 3, 4])).toBe(5);
		expect(sliderMax(13.6, [10, 20, 80, 90])).toBe(100);
		expect(sliderMax(3, [])).toBe(10);
		expect(sliderMax(3, [5000, 6000, 7000])).toBe(200);
	});
});

describe('percent or absolute APS', () => {
	const ph = { pct_change: -1.2, abs_change: -0.09, abs_unit: 'pH' };
	const kpa = { pct_change: 4, abs_change: 0.5, abs_unit: 'kPa' };
	const noAbs = { pct_change: 9, abs_change: null, abs_unit: null };
	const unknownUnit = { pct_change: 9, abs_change: 2, abs_unit: null };
	const abs = (value: number, unit: string): ApsSpec => ({ kind: 'absolute', value, unit });

	it('a percentage is compared with the percent change only', () => {
		expect(judgeRow(ph, percentSpec(1.5))).toBe('within');
		expect(judgeRow(ph, percentSpec(1))).toBe('exceeds');
		expect(judgeRow({ pct_change: null, abs_change: 5, abs_unit: 'pH' }, percentSpec(1))).toBe('not_computable');
	});
	it('an absolute APS is compared with the absolute change, strictly, sign ignored', () => {
		expect(judgeRow(ph, abs(0.04, 'pH'))).toBe('exceeds');
		expect(judgeRow(ph, abs(0.09, 'pH'))).toBe('within');
		expect(judgeRow(ph, abs(0.1, 'pH'))).toBe('within');
	});
	it('a row in another unit, with no absolute change or with an unrecognised unit is not judged', () => {
		expect(judgeRow(kpa, abs(3, 'mmHg'))).toBe('not_computable');
		expect(judgeRow(noAbs, abs(3, 'mmHg'))).toBe('not_computable');
		expect(judgeRow(unknownUnit, abs(1, 'mmHg'))).toBe('not_computable');
		expect(measuredValue(kpa, 'absolute', 'kPa')).toBe(0.5);
		expect(measuredValue(kpa, 'absolute', null)).toBe(null);
	});
	it('an absolute APS that has not been entered judges nothing', () => {
		expect(judgeRow(ph, abs(NaN, 'pH'))).toBe('not_computable');
		expect(cleanAbsolute(0)).toBeNaN();
		expect(cleanAbsolute(-1)).toBeNaN();
		expect(cleanAbsolute(0.0300000001)).toBe(0.03);
	});
	it('counts and lists units from the rows, most frequent first', () => {
		expect(unitCounts([ph, kpa, kpa, noAbs, unknownUnit])).toEqual([{ unit: 'kPa', n: 2 }, { unit: 'pH', n: 1 }]);
		const s = summarizeValues([0.5, -0.02, null, 0.03], 0.03);
		expect([s.rows, s.plottable, s.exceeds, s.within, s.notPlottable]).toEqual([4, 3, 1, 2, 1]);
	});
});

describe('the default APS of an analyte', () => {
	it('is a percentage unless the record carries an absolute value and its unit', () => {
		expect(defaultSpec({ aps_percent: 1.5 })).toEqual({ kind: 'percent', value: 1.5, unit: null });
		expect(defaultSpec({ aps_percent: 1.5, aps_kind: 'percent', aps_absolute: '', aps_absolute_unit: '' })).toEqual({ kind: 'percent', value: 1.5, unit: null });
		expect(defaultSpec({ aps_percent: 1.5, aps_kind: 'absolute', aps_absolute: 0.03, aps_absolute_unit: 'pH' })).toEqual({ kind: 'absolute', value: 0.03, unit: 'pH' });
		expect(defaultSpec({ aps_percent: 1.5, aps_kind: 'absolute', aps_absolute: 0.03, aps_absolute_unit: '' }).kind).toBe('percent');
		expect(defaultSpec({ aps_percent: 1.5, aps_kind: 'absolute', aps_absolute: 0, aps_absolute_unit: 'pH' }).kind).toBe('percent');
	});
	it('two APS are the same only in kind, unit and value', () => {
		expect(sameSpec({ kind: 'absolute', value: 0.03, unit: 'pH' }, { kind: 'absolute', value: 0.03, unit: 'pH' })).toBe(true);
		expect(sameSpec({ kind: 'absolute', value: 0.03, unit: 'pH' }, { kind: 'absolute', value: 0.03, unit: 'kPa' })).toBe(false);
		expect(sameSpec({ kind: 'percent', value: 3, unit: null }, { kind: 'absolute', value: 3, unit: '%' })).toBe(false);
	});
});

describe('absolute changes in the reporting unit (schema 1.2)', () => {
	const abs = (value: number, unit: string): ApsSpec => ({ kind: 'absolute', value, unit });
	const kpaRow = { pct_change: 4, abs_change: 0.5, abs_unit: 'kPa', abs_change_std: 3.75031, abs_unit_std: 'mmHg' };
	const seconds = { pct_change: 2, abs_change: 0.3, abs_unit: 's', abs_change_std: null, abs_unit_std: null };
	it('a change printed in kPa is judged in mmHg by its converted value', () => {
		expect(standardChange(kpaRow)).toEqual({ value: 3.75031, unit: 'mmHg' });
		expect(judgeRow(kpaRow, abs(3, 'mmHg'))).toBe('exceeds');
		expect(judgeRow(kpaRow, abs(4, 'mmHg'))).toBe('within');
		expect(judgeRow(kpaRow, abs(0.1, 'kPa'))).toBe('not_computable');
	});
	it('a change that cannot be converted is not judged, although the row states one', () => {
		expect(standardChange(seconds)).toEqual({ value: null, unit: null });
		expect(judgeRow(seconds, abs(0.2, 'INR'))).toBe('not_computable');
		expect(judgeRow(seconds, abs(0.2, 's'))).toBe('not_computable');
		expect(unitCounts([kpaRow, kpaRow, seconds])).toEqual([{ unit: 'mmHg', n: 2 }]);
	});
});

describe('an absolute value in percent is not written like a relative one', () => {
	it('writes the unit "%" of an absolute APS or change as percentage points', async () => {
		const f = await import('../../src/lib/format');
		expect(f.apsSpec({ kind: 'percent', value: 1, unit: null })).toBe('1 %');
		expect(f.apsSpec({ kind: 'absolute', value: 1, unit: '%' })).toBe('1 % points');
		expect(f.apsSpec({ kind: 'absolute', value: 0.03, unit: 'pH' })).toBe('0.03 pH');
		expect(f.apsSpec({ kind: 'absolute', value: NaN, unit: '%' })).toBe('absolute (% points), not entered');
		expect(f.absChange(2.4, '%')).toBe('+2.4 % points');
		expect(f.absChange(-3, 'mmHg')).toBe('−3 mmHg');
		expect(f.absUnit(null)).toBe('');
	});
});
