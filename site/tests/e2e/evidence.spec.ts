import fs from 'node:fs';
import { expect, test } from '@playwright/test';
import { analyteIds, exceedCounts, explorerReady, int, manifest, readJson, totalRows } from './helpers';

// What the pages say about the strength, the form and the origin of the evidence. Which analyte
// shows what is a property of the data, so every example is looked up in it.
const ids = analyteIds();
const stats = readJson('stats.json');
const analytes = readJson('analytes.json');

/** The first analyte with a row under a note filter, opened on that filter. */
async function firstWithNote(page: import('@playwright/test').Page, note: string) {
	for (const id of ids) {
		await page.goto(`analyte/${id}/?note=${note}`);
		await expect(page.getByTestId('evidence-table').or(page.locator('div.state').first()).first()).toBeVisible({ timeout: 45_000 });
		if (await page.getByTestId('evidence-table').isVisible()) return id;
	}
	return null;
}

test('rows whose direction and sign disagree are drawn apart, counted, and explained', async ({ page }) => {
	test.skip(!stats.sign_conflicts, 'the data hold no such row');
	const id = (await firstWithNote(page, 'sign_conflict'))!;
	await explorerReady(page);
	const n = await totalRows(page);
	const [, numeric] = await exceedCounts(page);
	expect(numeric).toBe(n);
	await expect(page.getByTestId('conflict-note')).toContainText(`${n} result`);
	const row = page.locator('[role="row"]').filter({ has: page.locator('.idbtn') }).first();
	await expect(row.locator('.c-note')).toContainText('Direction and sign disagree');
	// they count under no direction: the direction chart holds only its own class for them
	await page.locator('.idbtn').first().click();
	await expect(page.getByTestId('drawer').getByTestId('row-notes')).toContainText('contradict each other');
	await page.keyboard.press('Escape');
	// without the filter every numeric result is still drawn, and the note stays
	await page.goto(`analyte/${id}/`);
	await explorerReady(page);
	await expect(page.getByTestId('conflict-note')).toContainText(`${n} result`);
	await expect(page.locator('.plot svg g[aria-label="dot"] :is(circle, path)')).toHaveCount((await exceedCounts(page))[1]);
});

test('a ranking says how many sources stand behind it, and thin evidence never leads it', async ({ page }) => {
	for (const id of ids) {
		await page.goto(`analyte/${id}/`);
		await explorerReady(page);
		const items = page.locator('.live ~ * li:has(.fill), li:has(.fill)');
		if (!(await items.count())) continue;
		const thin = await items.evaluateAll((els) => els.map((e) => ({ thin: e.classList.contains('thin'), text: e.textContent ?? '' })));
		const withShare = thin.filter((x) => /\d+ of \d+ · \d+ source/.test(x.text.replace(/,/g, '')));
		expect(withShare.length, id).toBeGreaterThan(0);
		const firstThin = withShare.findIndex((x) => x.thin);
		if (firstThin >= 0) expect(withShare.slice(firstThin).every((x) => x.thin), id).toBe(true);
		for (const x of withShare) {
			const [, n, k] = x.text.replace(/,/g, '').match(/\d+ of (\d+) · (\d+) source/)!.map(Number);
			expect(x.thin, `${id}: ${x.text}`).toBe(n < 5 || k < 2);
		}
	}
});

test('an analyte with several forms has a filter for them, and the others have none', async ({ page }) => {
	const withForms = analytes.filter((a: any) => a.variant_label);
	const without = analytes.find((a: any) => !a.variant_label);
	for (const a of withForms) {
		await page.goto(`analyte/${a.analyte_id}/`);
		await explorerReady(page);
		const menu = page.getByTestId(`filter-${a.variant_label.toLowerCase().replace(/\W+/g, '-')}`);
		await menu.locator('summary').click();
		const forms = Object.entries(stats.measurand_variants[a.analyte_folder]).sort((x: any, y: any) => y[1] - x[1]) as [string, number][];
		await expect(menu.getByRole('checkbox')).toHaveCount(forms.length);
		await menu.getByRole('checkbox').first().check();
		await expect(page).toHaveURL(/variant=/);
		await expect.poll(() => totalRows(page)).toBe(forms[0][1]);
	}
	await page.goto(`analyte/${without.analyte_id}/`);
	await explorerReady(page);
	await expect(page.getByTestId('filter-form')).toHaveCount(0);
});

test('the study appraisal filters the rows and can be shown as columns', async ({ page }) => {
	await page.goto(`analyte/${ids[0]}/`);
	await explorerReady(page);
	const all = await totalRows(page);
	const menu = page.getByTestId('filter-study-appraisal');
	await menu.locator('summary').click();
	await expect(menu.locator('fieldset')).toHaveCount(4);
	await menu.locator('fieldset').nth(1).getByRole('checkbox').first().check();
	await expect(page).toHaveURL(/design=/);
	await expect.poll(() => totalRows(page)).toBeLessThan(all);
	await page.keyboard.press('Escape');
	await page.getByText('Columns', { exact: true }).click();
	await page.getByRole('checkbox', { name: 'Study design appropriate' }).last().check();
	await expect(page.getByRole('columnheader', { name: 'Study design appropriate' })).toBeVisible();
});

test('a possible repeat names the other rows, and its links open them', async ({ page }) => {
	test.skip(!stats.possible_repeats, 'the data hold none');
	await firstWithNote(page, 'also_listed');
	await page.locator('.idbtn').first().click();
	const notes = page.getByTestId('drawer').getByTestId('row-notes');
	await expect(notes).toContainText('Possible repeat');
	const link = notes.locator('a.rid').first();
	const other = (await link.textContent())!.trim();
	await link.click();
	await expect(page).toHaveURL(new RegExp(`/row/\\?id=`));
	await expect(page.getByTestId('row-view').getByTestId('row-id')).toHaveText(other);
	await page.goto('methods/');
	await expect(page.locator('main, body').first()).toContainText(`${int(stats.possible_repeats)} of ${int(stats.generated_rows)} rows`);
});

test('a corrected identifier is explained, and the copied citation holds one DOI', async ({ page, context }) => {
	test.skip(!stats.corrected_identifiers, 'the data hold none');
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	await firstWithNote(page, 'corrected');
	await page.locator('.idbtn').first().click();
	const drawer = page.getByTestId('drawer');
	await expect(drawer.getByTestId('row-notes')).toContainText('Identifier corrected');
	const doi = (await drawer.getByTestId('doi-link').locator('.mono').textContent())!;
	await drawer.getByRole('button', { name: 'Copy citation' }).click();
	await expect(drawer.getByText('Citation copied')).toBeVisible();
	const text = await page.evaluate(() => navigator.clipboard.readText());
	expect(text.match(/10\.\d{4,9}\/\S+/g)).toEqual([doi]);
});

test('a row permalink answers 200, and both forms of the address show the same row', async ({ page, context }) => {
	await context.grantPermissions(['clipboard-read', 'clipboard-write']);
	await page.goto(`analyte/${ids[0]}/`);
	await explorerReady(page);
	const id = (await page.locator('.idbtn').first().getAttribute('title'))!;
	await page.locator('.idbtn').first().click();
	await page.getByTestId('drawer').getByRole('button', { name: 'Copy permalink' }).click();
	await expect(page.getByTestId('drawer').getByText('Link copied')).toBeVisible();
	const link = await page.evaluate(() => navigator.clipboard.readText());
	expect(new URL(link).searchParams.get('id')).toBe(id);
	// the copied link carries the public address of the site, where one is set; the path is the same here
	const res = await page.goto(new URL(link).pathname + new URL(link).search);
	expect(res!.status()).toBe(200);
	await expect(page.getByTestId('row-view').getByTestId('row-id')).toHaveText(id);
	await expect(page.getByTestId('row-view').locator('dl')).toBeVisible({ timeout: 45_000 });
	await page.goto(`row/${id}/`);
	await expect(page.getByTestId('row-view').getByTestId('row-id')).toHaveText(id);
	await page.goto('row/');
	await page.getByLabel('Identifier of the row').fill(id);
	await page.getByRole('button', { name: 'Open' }).click();
	await expect(page.getByTestId('row-view').getByTestId('row-id')).toHaveText(id);
});

test('a row page with a long identifier does not widen a narrow screen', async ({ page }) => {
	await page.setViewportSize({ width: 375, height: 812 });
	await firstWithNote(page, 'corrected');
	const row = (await page.locator('.idbtn').first().getAttribute('title'))!;
	await page.goto(`row/?id=${row}`);
	await expect(page.getByTestId('row-view').locator('dl')).toBeVisible({ timeout: 45_000 });
	expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});

test('column definitions open by a tap', async ({ page }) => {
	await page.goto(`analyte/${ids[0]}/`);
	await explorerReady(page);
	await page.locator('.idbtn').first().click();
	const first = readJson('data_dictionary.json')[0];
	const drawer = page.getByTestId('drawer');
	const name = drawer.locator('dl dt button').first();
	await expect(name).toHaveAttribute('aria-expanded', 'false', { timeout: 45_000 });
	await name.click();
	await expect(name).toHaveAttribute('aria-expanded', 'true');
	await expect(drawer.locator('dd.def')).toHaveText(first.definition);
});

test('the search takes several words, the analyte by name, and both spellings', async ({ page }) => {
	const total = async (q: string) => {
		await page.goto(`search/?q=${encodeURIComponent(q)}`);
		await expect(page.getByTestId('search-summary')).toContainText('evidence rows match', { timeout: 45_000 });
		return Number((await page.getByTestId('search-summary').textContent())!.replace(/,/g, '').match(/(\d+) evidence rows/)![1]);
	};
	expect(await total('hemolysis')).toBe(await total('haemolysis'));
	// an analyte and one of its causes, in either order
	const top = readJson('interferents.json').filter((i: any) => /^[A-Z][a-z]+$/.test(i.interferent_canonical)).sort((a: any, b: any) => b.evidence_rows - a.evidence_rows)[0];
	const analyte = analytes.find((a: any) => a.analyte_folder === top.analyte_folder).component.replace(/\(.*\)/, '').trim();
	const n = await total(`${analyte} ${top.interferent_canonical}`);
	expect(n).toBeGreaterThanOrEqual(top.evidence_rows);
	expect(await total(`${top.interferent_canonical} ${analyte}`)).toBe(n);
	// a whole row id finds that row alone; a part of one is not text to search
	await page.goto(`analyte/${ids[0]}/`);
	await explorerReady(page);
	const id = (await page.locator('.idbtn').first().getAttribute('title'))!;
	expect(await total(id)).toBe(1);
	expect(await total(id.split('.')[1])).toBe(0);
});

test('the sources of a selection are listed and exported as RIS', async ({ page }) => {
	await page.goto(`analyte/${ids[0]}/`);
	await explorerReady(page);
	const block = page.getByTestId('sources');
	const n = Number((await block.locator('h2 .muted').textContent())!.replace(/,/g, ''));
	expect(n).toBeGreaterThan(0);
	await block.locator('summary').click();
	await expect(block.locator('ol li').first()).toBeVisible({ timeout: 45_000 });
	const [download] = await Promise.all([page.waitForEvent('download'), block.getByTestId('download-ris').click()]);
	expect(download.suggestedFilename()).toMatch(/\.ris$/);
	const text = fs.readFileSync((await download.path())!, 'utf8');
	expect(text.match(/^TY {2}- /gm)?.length).toBe(n);
	expect(text.match(/^ER {2}- /gm)?.length).toBe(n);
	expect(text).not.toContain('Reference not found');
});

test('the state of the data is shown in the footer, on How to cite and on analyte pages', async ({ page }) => {
	const v = manifest().data_version;
	test.skip(!v?.commit, 'built outside a git checkout');
	for (const route of ['', 'cite/', `analyte/${ids[0]}/`]) {
		await page.goto(route);
		await expect(page.locator('footer').getByTestId('data-version')).toContainText(v.commit.slice(0, 7));
		await expect(page.locator('footer').getByTestId('data-version')).toContainText(`${int(manifest().row_count)} rows`);
		if (route) await expect(page.getByTestId('data-version').first()).toContainText(v.commit.slice(0, 7));
	}
});

test('the public changelog holds no entry about the maintainers’ tools', async ({ page }) => {
	await page.goto('changelog/');
	for (const text of await page.locator('.prose li').allTextContents()) expect(text.trim()).not.toMatch(/^(Manager|Sessions|Importer|Tools)\b.*:/);
	await expect(page.locator('.prose li').first()).toBeVisible();
});

test('at 375 px every page is in the menu, and what sticks leaves room for the content', async ({ page }) => {
	await page.setViewportSize({ width: 375, height: 812 });
	await page.goto(`analyte/${ids[0]}/`);
	await explorerReady(page);
	await page.evaluate(() => window.scrollTo(0, 1500));
	const box = () =>
		page.evaluate(() => {
			const nav = document.querySelector('header.nav')!.getBoundingClientRect();
			const bar = document.querySelector('.toolbar')!.getBoundingClientRect();
			return { gap: Math.round(Math.abs(bar.top - nav.bottom)), bottom: bar.bottom };
		});
	await expect.poll(async () => (await box()).gap).toBeLessThanOrEqual(1);
	expect((await box()).bottom).toBeLessThan(130);
	await page.getByTestId('aps-toggle').click();
	await expect(page.getByTestId('aps-input')).toBeVisible();
	const nav = page.getByRole('navigation', { name: 'Main' });
	await nav.locator('summary').click();
	for (const name of ['Methods', 'Dictionary', 'Downloads', 'About']) await expect(nav.getByRole('link', { name, exact: true })).toBeInViewport();
	await nav.getByRole('link', { name: 'Downloads', exact: true }).click();
	await expect(page.getByRole('heading', { level: 1, name: 'Downloads' })).toBeVisible();
});

test('no filter panel runs off the screen', async ({ page }) => {
	const id = (analytes.find((a: any) => a.variant_label) ?? analytes[0]).analyte_id;
	for (const width of [375, 820, 1280]) {
		await page.setViewportSize({ width, height: 812 });
		await page.goto(`analyte/${id}/`);
		await explorerReady(page);
		if (width === 375) await page.locator('.filters > summary').click();
		for (const menu of await page.locator('.menus details').all()) {
			await menu.locator('summary').click();
			await expect.poll(async () => {
				const r = (await menu.locator('.pop').boundingBox())!;
				return r.x >= 0 && r.x + r.width <= width;
			}, `${await menu.getAttribute('data-testid')} at ${width}`).toBe(true);
			await menu.locator('summary').click();
		}
	}
});

test('the address of a merged concept, and a filter that names it, lead to the concept that took it over', async ({ page }) => {
	const interferents = readJson('interferents.json');
	const renamed = Object.entries(stats.renamed_concepts ?? {}) as [string, string][];
	test.skip(!renamed.length, 'no concept was merged');
	for (const [old, now] of renamed) {
		const address = /^[\w-][\w -]*$/.test(old) ? encodeURIComponent(old) : old.toLowerCase().replace(/[^a-z0-9]+/g, '_');
		expect((await page.goto(`concept/${address}/`))!.status()).toBe(200);
		await expect(page).toHaveURL(new RegExp(`/concept/${now}/$`));
		await expect(page.getByRole('heading', { level: 1 })).not.toContainText('Now part of');
	}
	const [old, now] = renamed[0];
	const folder = interferents.find((i: any) => i.concept === now && i.evidence_rows > 0).analyte_folder;
	await page.goto(`analyte/${analytes.find((a: any) => a.analyte_folder === folder).analyte_id}/?concept=${encodeURIComponent(old)}`);
	await explorerReady(page);
	await expect(page).toHaveURL(new RegExp(`concept=${now}`));
});
