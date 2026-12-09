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

test('a link with an absolute APS needs no unit: it is the reporting unit of the analyte', async ({ page }) => {
	await page.goto('analyte/po2/?apsin=abs&aps=3');
	await expect(page.getByTestId('result-summary')).toContainText('3 mmHg APS (custom)');
	await expect(page.getByTestId('aps-unit')).toHaveValue('mmHg');
});

test('changes reported in another unit are converted, and the source value stays visible', async ({ page }) => {
	// pO2 is reported in mmHg; a quarter of its absolute changes are printed in kPa
	await page.goto('analyte/po2/?apsin=abs&aps=3');
	await expect(page.getByTestId('result-summary')).toContainText('numeric results exceed the 3 mmHg APS');
	await expect(page.getByTestId('aps-unit').locator('option')).toHaveCount(1);
	await expect(page.getByTestId('aps-unit')).toContainText('mmHg (');
	const n = (t: string | null) => Number(/of ([\d,]+) numeric results exceed/.exec(t ?? '')?.[1].replace(',', ''));
	expect(n(await page.getByTestId('result-summary').textContent())).toBeGreaterThan(280);
	await expect(page).not.toHaveURL(/apsunit=/);
	// a converted cell carries the printed value in its title, for sighted and screen-reader users
	const converted = page.locator('[role="rowgroup"] span[title*="In the source"]').first();
	await expect(converted).toHaveAttribute('title', /In the source: [+\u2212][\d.]+ kPa, converted to mmHg/);
	await converted.click();
	await expect(page.getByTestId('abs-source')).toContainText(/In the source: [+\u2212][\d.]+ kPa, converted to mmHg/);
});

test('a link that names another unit is read in the reporting unit, without its number', async ({ page }) => {
	await page.goto('analyte/po2/?apsin=abs&apsunit=kPa&aps=0.5');
	await expect(page.getByTestId('aps-unit')).toHaveValue('mmHg');
	await expect(page.getByTestId('aps-state')).toContainText('Enter an absolute APS');
	await expect(page).not.toHaveURL(/apsunit=|aps=0\.5/);
});

test('a unit of another kind is not converted: seconds are not an INR', async ({ page }) => {
	await page.goto('analyte/inr/?apsin=abs&aps=0.2');
	await expect(page.getByTestId('result-summary')).toContainText('0.2 INR APS (custom)');
	// about a thousand INR rows are judged; the changes printed in seconds (another thousand) are not
	const judged = Number(/of ([\d,]+) numeric results exceed/.exec((await page.getByTestId('result-summary').textContent()) ?? '')?.[1].replace(',', ''));
	expect(judged).toBeGreaterThan(900);
	expect(judged).toBeLessThan(1200);
	await expect(page.getByTestId('aps-unit').locator('option')).toHaveCount(1);
});
