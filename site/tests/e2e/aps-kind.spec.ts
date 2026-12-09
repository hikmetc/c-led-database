import { expect, test } from '@playwright/test';

/** The APS can be a percentage or an absolute value in a unit, on every analyte page. */
test('an absolute APS judges the rows by their absolute change in the chosen unit', async ({ page }) => {
	await page.goto('analyte/ph/');
	await expect(page.getByTestId('result-summary')).toContainText('numeric results exceed');
	await expect(page.getByTestId('aps-state')).toContainText('Default APS');
	const percentSummary = await page.getByTestId('result-summary').textContent();

	// switching to absolute judges nothing until a value is entered, and says so
	await page.getByTestId('aps-kind-absolute').click();
	await expect(page.getByTestId('aps-state')).toContainText('Enter an absolute APS');
	await expect(page.getByTestId('result-summary')).toContainText('Enter an absolute APS to judge them');
	await expect(page).toHaveURL(/apsin=abs/);
	await expect(page.getByTestId('aps-unit')).toHaveValue('pH');
	// the rows that can be judged are already drawn, without a band
	await expect.poll(async () => page.locator('figure svg circle, figure svg path[d*="M"]').count()).toBeGreaterThan(20);
	// an unusable entry is refused in words and does not stay in the box
	const box = page.getByTestId('aps-input');
	await box.fill('0');
	await box.blur();
	await expect(page.getByRole('alert')).toContainText('greater than 0');
	await expect(box).toHaveValue('');

	// 0.03 pH: more rows exceed than under the default 1.5 % (about 0.11 pH at pH 7.40)
	const input = page.getByTestId('aps-input');
	await input.fill('0.03');
	await input.blur();
	await expect(page).toHaveURL(/aps=0\.03/);
	await expect(page.getByTestId('result-summary')).toContainText('0.03 pH APS (custom)');
	const exceeds = (t: string | null) => Number(/([\d,]+) of [\d,]+ numeric results exceed/.exec(t ?? '')?.[1].replace(',', ''));
	expect(exceeds(await page.getByTestId('result-summary').textContent())).toBeGreaterThan(exceeds(percentSummary));

	// the view survives a reload, and Reset goes back to the default percentage
	await page.reload();
	await expect(page.getByTestId('aps-input')).toHaveValue('0.03');
	await expect(page.getByTestId('aps-unit')).toHaveValue('pH');
	await expect(page.getByTestId('result-summary')).toContainText('0.03 pH APS (custom)');
	await page.getByRole('button', { name: 'Reset' }).click();
	await expect(page.getByTestId('aps-state')).toContainText('Default APS');
	await expect(page).not.toHaveURL(/apsin=|aps=/);
});

test('a link with an absolute APS but no unit is completed with the unit it uses', async ({ page }) => {
	await page.goto('analyte/po2/?apsin=abs&aps=3');
	await expect(page.getByTestId('result-summary')).toContainText('3 mmHg APS (custom)');
	await expect(page).toHaveURL(/apsunit=mmHg/);
});

test('the unit of an absolute APS decides which rows can be judged', async ({ page }) => {
	await page.goto('analyte/po2/?apsin=abs&apsunit=kPa&aps=0.5');
	await expect(page.getByTestId('result-summary')).toContainText('0.5 kPa APS (custom)');
	const n = (t: string | null) => Number(/of ([\d,]+) numeric results exceed/.exec(t ?? '')?.[1].replace(',', ''));
	const kpa = n(await page.getByTestId('result-summary').textContent());
	// a row reported in the other unit shows its own change, not the "Not reported" of a missing value
	await page.getByTestId('only-not-plottable').click();
	// (its Change cell reads "+5 mmHg"; a row with no absolute change at all says so)
	await expect(page.locator('[role="rowgroup"]').last()).toContainText(/[+\u2212][\d.]+ mmHg/);
	await expect(page.locator('[role="rowgroup"]').last()).toContainText('No absolute change');
	// another unit asks for its own value: 0.5 kPa is not 0.5 mmHg
	await page.getByTestId('aps-unit').selectOption('mmHg');
	await expect(page.getByTestId('aps-state')).toContainText('Enter an absolute APS');
	await page.getByTestId('aps-input').fill('0.5');
	await page.getByTestId('aps-input').blur();
	await expect(page.getByTestId('result-summary')).toContainText('0.5 mmHg APS (custom)');
	const mmhg = n(await page.getByTestId('result-summary').textContent());
	expect(kpa).toBeGreaterThan(0);
	expect(mmhg).toBeGreaterThan(kpa);
});
