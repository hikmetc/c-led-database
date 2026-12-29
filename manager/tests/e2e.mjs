// End-to-end test of the manager's interface against a throwaway clone (see run.sh).
// Every step drives the real interface and then checks the repository itself.
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

// Playwright comes from the website's node_modules; run.sh starts this script from site/
const { chromium } = createRequire(path.join(process.cwd(), 'package.json'))('@playwright/test');
const mode = process.argv[2] ?? 'main';
const URL_ = process.env.MANAGER_TEST_URL;
const REPO = process.env.MANAGER_TEST_REPO;
const ORIGIN = process.env.MANAGER_TEST_ORIGIN;
const git = (...a) => execFileSync('git', a, { cwd: REPO, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
const head = () => git('rev-parse', 'HEAD');
const clean = () => git('diff', '--name-only', 'HEAD') === '' && git('ls-files', '--others', '--exclude-standard') === '';
let step = 0;
const ok = (cond, what) => {
	if (!cond) throw new Error(`FAILED: ${what}`);
	console.log(`  ok ${String(++step).padStart(2)}  ${what}`);
};
function csvRows(rel) {
	// a small RFC 4180 reader, enough to check the tables
	const text = fs.readFileSync(path.join(REPO, rel), 'utf8');
	const rows = [];
	let row = [], cell = '', q = false;
	for (let i = 0; i < text.length; i++) {
		const c = text[i];
		if (q) {
			if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') q = false; else cell += c;
		} else if (c === '"') q = true;
		else if (c === ',') { row.push(cell); cell = ''; }
		else if (c === '\n') { row.push(cell); rows.push(row); row = []; cell = ''; }
		else if (c !== '\r') cell += c;
	}
	if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
	return rows;
}
const csvRowsOf = (abs) => csvRows(path.relative(REPO, abs));
const rejected = () => (fs.existsSync(path.join(REPO, 'meta/rejected_rows.csv')) ? csvRows('meta/rejected_rows.csv').slice(1) : []);

const browser = await chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
const page = await browser.newPage({ viewport: { width: 1320, height: 860 } });
const errors = [];
const alerts = [];
page.on('pageerror', (e) => errors.push(e.message));
// a refused plan answers 400 on purpose; the browser logs that as a console error, which is expected
page.on('console', (m) => m.type() === 'error' && !/favicon|status of 400/.test(m.text()) && errors.push(m.text()));
page.on('dialog', (d) => { alerts.push(d.message()); d.accept(); });

const nav = async (name) => { await page.click(`button[data-view=${name}]`); await page.waitForSelector('#main h1'); };
/** Wait for the running operation to end; returns its title ("Done" / "Not done") and log. */
async function finish() {
	await page.waitForFunction(() => document.querySelector('#done') && !document.querySelector('#done').disabled, null, { timeout: 600000 });
	const title = await page.textContent('#sheet-body h2');
	const log = await page.textContent('#log');
	await page.click('#done');
	return { title, log };
}
/** The plan sheet is open: read it, then confirm or cancel. */
async function plan({ confirm = true } = {}) {
	try {
		await page.waitForSelector('#go', { timeout: 20000 });
	} catch {
		// say what the interface showed instead of a plan
		throw new Error(`no plan was shown. The sheet says: ${(await page.textContent('#sheet-body')).replace(/\s+/g, ' ').slice(0, 400)}`);
	}
	const text = await page.textContent('#sheet-body');
	if (!confirm) { await page.click('#sheet-body [data-close]'); return { text }; }
	await page.click('#go');
	return { text, ...(await finish()) };
}
const DB = () => page.evaluate(() => db);
const openTable = async (analyte, file) => { await nav('database'); await page.click(`[data-analyte="${analyte}"]`); await page.click(`[data-file="${file}"]`); await page.waitForSelector('table.grid'); };

await page.goto(URL_);
await page.waitForSelector('.places');

if (mode === 'rollback') {
	// the server was started so that every build fails: nothing may remain changed
	const db0 = await DB();
	const a = db0.find((x) => x.tables.length > 1);
	const t = a.tables[0];
	const before = head();
	const file = `${a.folder}/database/${t.file}`;
	const content = fs.readFileSync(path.join(REPO, file));
	await openTable(a.folder, t.file);
	await page.click('td.cell[data-row="1"][data-col="25"]'); await page.fill('#val', 'must be rolled back'); await page.click('#ok');
	await page.click('#save');
	let r = await plan();
	ok(r.title === 'Not done' && /Restored\. Nothing was changed/.test(r.log), 'a failed edit reports "Not done" and restores the files');
	ok(head() === before && clean() && fs.readFileSync(path.join(REPO, file)).equals(content), 'after the failed edit the repository is exactly as before');
	await openTable(a.folder, t.file);
	await page.click('#deltable');
	r = await plan();
	ok(r.title === 'Not done' && head() === before && clean() && fs.existsSync(path.join(REPO, file)), 'a failed table deletion is undone: file and registry are back');
	ok(errors.length === 0, `no JavaScript errors (${errors.join(' | ')})`);
	await browser.close();
	process.exit(0);
}

// Four parts that do not need each other: `data` (tables, imports, publishing), `lists` (unsaved
// changes, finding and sorting, forms, several imports), `sessions` (research) and `discovery`
// (literature screening). run.sh runs them side by side, each in its own clone.
let s, p;
const origin = (...a) => execFileSync('git', ['--git-dir', ORIGIN, ...a], { encoding: 'utf8' }).trim();
if (mode === 'data') {
// ---------------------------------------------------------------- overview and archive
s = await page.evaluate(() => S);
ok(s.local.rows === s.github.rows && s.unpublished.commits.length === 0, 'overview: this Mac and GitHub start with the same data');
ok((await page.textContent('#n-archive')) === '2', 'two archive runs are waiting to be imported');
await nav('archive');
const chips = await page.$$eval('.item', (els) => els.map((e) => e.textContent.replace(/\s+/g, ' ')));
ok(chips.some((c) => /bad header/.test(c) && /Cannot be imported/.test(c) && !/Import…/.test(c)), 'a run with the wrong columns is shown as not importable, without an Import button');
ok(chips.some((c) => /No extraction table/.test(c)), 'a run without an extraction table is shown as such');
await page.click('#reload'); await page.waitForSelector('.list');
ok(!(await page.textContent('#main')).includes('cannot read') && (await page.$$('[data-import]')).length === 2, 'Rescan reloads the archive list');

// ---------------------------------------------------------------- edit, delete, add in a large table (second page)
let db = await DB();
const big = db.flatMap((a) => a.tables.map((t) => ({ ...t, analyte: a.folder }))).sort((x, y) => y.rows - x.rows)[0];
const bigFile = `${big.analyte}/database/${big.file}`;
let rows0 = csvRows(bigFile);
const notes = rows0[0].indexOf('Notes');
await openTable(big.analyte, big.file);
await page.click('#next'); await page.waitForSelector('td.cell[data-row="150"]');
await page.click(`td.cell[data-row="150"][data-col="${notes}"]`); await page.fill('#val', 'edited by the manager test, "quoted", with a comma'); await page.click('#ok');
await page.check('[data-del="160"]');
await page.click('#add'); await page.check('#copy'); await page.fill(`#f${notes}`, 'row added by the manager test'); await page.click('#ok');
let h0 = head();
await page.click('#save');
p = await plan({ confirm: false });
ok(/\.0150\b/.test(p.text) && /\.0160\b/.test(p.text) && /Add a row at the end/.test(p.text) && /never used again/.test(p.text) && /other rows keep their ids/.test(p.text), 'the plan names the edited row, the deleted row, the added row, and says that only the deleted id is retired');
ok(head() === h0 && clean(), 'cancelling the plan changes nothing');
await page.click('#save');
p = await plan();
let rows1 = csvRows(bigFile);
ok(p.title === 'Done' && git('rev-list', '--count', `${h0}..HEAD`) === '1', 'confirming saves one local commit');
ok(rows1.length === rows0.length && rows1[150][notes] === 'edited by the manager test, "quoted", with a comma', 'the edited value is stored exactly, quotes and comma included');
ok(JSON.stringify(rows1[160]) === JSON.stringify(rows0[161]) && rows1[rows1.length - 1][notes] === 'row added by the manager test', 'row 160 is gone, the next row moved up, the new row is last');
ok(JSON.stringify(rows1.slice(0, 150)) === JSON.stringify(rows0.slice(0, 150)), 'every other row is untouched');
{
	// permanent ids: the corrected row keeps its id, the deleted id is retired, the row after it keeps its own, the added row gets a number never used
	const stem = path.basename(bigFile).replace(/\.csv$/, '');
	const led = fs.readFileSync(path.join(REPO, 'meta/row_ids.csv'), 'utf8').split('\n').filter((l) => l.includes(`.${stem}.`)).map((l) => l.split(','));
	const status = (n) => led.find((e) => e[0].endsWith(`.${String(n).padStart(4, '0')}`))?.[1];
	const active = led.filter((e) => e[1] === 'active').map((e) => Number(e[0].slice(-4)));
	const before = Math.max(...led.filter((e) => e !== led.filter((x) => x[1] === 'active').at(-1)).map((e) => Number(e[0].slice(-4))));
	ok(status(150) === 'active' && status(160) === 'retired' && status(161) === 'active' && active.length === rows1.length - 1 && active.at(-1) > before && active[159] === 161,
		'the corrected row keeps its id, the deleted id is retired, the next row keeps its own, and the added row gets a number that was never used');
}
ok(clean(), 'the working tree is clean after the operation');

// ---------------------------------------------------------------- a foreign uncommitted change blocks operations
fs.appendFileSync(path.join(REPO, 'README.md'), '\nstray edit\n');
await openTable(big.analyte, big.file);
await page.click('#deltable'); await page.waitForSelector('#sheet-body [data-close]');
ok(/uncommitted changes/.test(await page.textContent('#sheet-body')), 'an operation is refused while the repository holds changes the app did not make');
await page.click('#sheet-body [data-close]');
git('checkout', '--', 'README.md');

// ---------------------------------------------------------------- screening of the database, rejection
await nav('screening'); await page.waitForSelector('#rescan', { timeout: 180000 });
const sa = await page.evaluate(() => screenAll);
const target = sa.tables.find((t) => t.rejected >= 2);
ok(!!target, 'the database-wide screening lists tables with rows to reject');
const tFile = `${target.analyte}/database/${target.file}`;
let n0 = csvRows(tFile).length, rj0 = rejected().length;
await page.click(`[data-screen="${target.analyte}|${target.file}"]`); await page.waitForSelector('[data-auto]');
const reasons = await page.$$eval('.srow .why', (els) => els.map((e) => e.textContent));
ok(reasons.length >= 2 && reasons.every((r) => r.length > 20), 'each rejected row comes with a concrete reason');
await page.uncheck('[data-auto]'); // keep the first one anyway
await page.click('#ok');
p = await plan();
ok(p.title === 'Done' && csvRows(tFile).length === n0 - (target.rejected - 1), 'the unticked row is kept, the others are removed');
let rj = rejected();
ok(rj.length === rj0 + target.rejected - 1 && rj[rj.length - 1][4] === 'automatic' && rj[rj.length - 1][3].length > 20, 'rejected rows are archived with criterion, reason and "automatic"');

// manual rejection of ticked rows
const small = db.flatMap((a) => a.tables.map((t) => ({ ...t, analyte: a.folder }))).filter((t) => t.rows > 5 && t.file !== big.file && t.file !== target.file)[0];
await openTable(small.analyte, small.file);
await page.check('[data-del="2"]'); await page.click('#rejectsel');
await page.selectOption('#why', 'other'); await page.click('#ok');
ok(alerts.some((a) => /describe the reason/.test(a)), 'a manual rejection for "other" needs a note');
await page.fill('#note', 'manager test: wrong paper'); await page.click('#ok');
p = await plan();
rj = rejected();
ok(p.title === 'Done' && rj[rj.length - 1][4] === 'manual' && /manager test: wrong paper/.test(rj[rj.length - 1][3]), 'the manual rejection is archived with the note');

// ---------------------------------------------------------------- import: new cause for an existing analyte
await nav('archive');
await page.click('[data-import$="potassium__testcause/2026-11-27_1100__APS-0.4"]'); await page.waitForSelector('#an');
ok((await page.inputValue('#an')) === 'potassium_serum' && (await page.inputValue('#cause')) === '__new__' && (await page.inputValue('#key')) === 'test_cause', 'the import form recognises the analyte and proposes a new cause');
await page.fill('#concept', 'toxin'); await page.click('#ok');
await page.waitForSelector('#dois'); await page.click('#ok');
p = await plan();
ok(p.title === 'Done' && csvRows('potassium_serum/database/potassium_testcause_20261127-1100_APS0.4_extraction_table.csv').length === 6, 'the run is imported into the database folder with its 5 rows');
ok(/"test_cause": \("Test cause", "toxin"\)/.test(fs.readFileSync(path.join(REPO, 'scripts/registry.py'), 'utf8')), 'the new cause is registered');

// ---------------------------------------------------------------- a repeated search: only its new rows are added
{
	const run = `${process.env.MANAGER_TEST_ARCHIVE}/potassium__testcause/2026-12-20_0900__APS-0.4`;
	fs.mkdirSync(`${run}/04_extraction`, { recursive: true });
	fs.writeFileSync(`${run}/00_parameters.json`, JSON.stringify({ run_id: 'potassium_testcause_20261220-0900_APS0.4', analyte: 'Potassium', interferent: 'test cause', aps: { text: '%0.4', percent: 0.4 }, created: '2026-12-20T09:00:00+03:00', scope: { interferent_original: 'Test cause' }, folder: { topic: 'potassium__testcause' } }));
	const rows = csvRows('potassium_serum/database/potassium_testcause_20261127-1100_APS0.4_extraction_table.csv');
	const at = (c) => rows[0].indexOf(c);
	const reworded = rows.slice(1).map((r) => { const x = [...r]; x[at('Baseline analyte concentration')] += ' [read again]'; return x; });
	const fresh = [1, 2].map((i) => { const x = [...rows[1]]; x[at('doi')] = '10.1234/manager.test.new'; x[at('Citation')] = 'Newman 2024.pdf'; x[at('Full reference (from PDF)')] = 'Newman A. An article found only by the repeated search of the manager test. J Test 2024;1:1-2'; x[at('Baseline analyte concentration')] = `4.${i} mmol/L`; return x; });
	const cell = (v) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
	fs.writeFileSync(`${run}/04_extraction/potassium_testcause_20261220-0900_APS0.4_extraction_table.csv`, [rows[0], ...reworded, ...fresh].map((r) => r.map(cell).join(',')).join('\r\n') + '\r\n');
	const before = fs.readFileSync(path.join(REPO, 'potassium_serum/database/potassium_testcause_20261127-1100_APS0.4_extraction_table.csv'), 'utf8');
	const added = 'potassium_serum/database/potassium_testcause_20261220-0900_APS0.4_extraction_table.csv';
	await nav('archive'); await page.click('#reload');
	await page.waitForSelector('[data-addnew*="2026-12-20_0900"]', { timeout: 60000 });
	await page.click('[data-addnew*="2026-12-20_0900"]'); await page.waitForSelector('#only');
	ok((await page.isChecked('#only')) && (await page.inputValue('#cause')) === 'test_cause' && !(await page.$('#dup')), 'a run of a cause the database has offers to add only its new rows');
	await page.click('#ok'); await page.waitForSelector('#picked');
	const cmp = await page.textContent('#sheet-body');
	ok(/2 rows will be added/.test(cmp) && /Newman 2024/.test(cmp) && /In the database already/.test(cmp), 'the comparison lists the new article and leaves out those the database has, although their rows read differently');
	await page.click('#ok'); await page.waitForSelector('#dois');
	ok(/2 rows/.test(await page.textContent('#sheet-body')), 'only the rows that would be added are screened');
	await page.click('#ok');
	p = await plan();
	ok(p.title === 'Done' && /No row that is in the database now is changed/.test(p.text) && csvRows(added).length === 3, 'the 2 new rows are in the database');
	ok(fs.readFileSync(path.join(REPO, 'potassium_serum/database/potassium_testcause_20261127-1100_APS0.4_extraction_table.csv'), 'utf8') === before, 'the rows that were there are unchanged');
	ok(clean() && /2 new rows/.test(git('log', '-1', '--format=%s')), 'the addition is saved as one commit that says how many rows are new');
	// the same run gets a newer table with one more article: added to its own table, which keeps its rows
	const more = [...fresh[0]]; more[at('doi')] = '10.1234/manager.test.later'; more[at('Citation')] = 'Later 2025.pdf'; more[at('Full reference (from PDF)')] = 'Later B. A full text that arrived after the first import of the manager test. J Test 2025;2:3-4';
	fs.writeFileSync(`${run}/04_extraction/potassium_testcause_20261220-0900_APS0.4_extraction_table_v2.csv`, [rows[0], ...reworded, ...fresh, more].map((r) => r.map(cell).join(',')).join('\n') + '\n');
	const two = csvRows(added);
	await nav('archive');
	ok(!(await page.$('[data-addnew*="2026-12-20_0900"]')), 'a run whose new rows were added is no longer waiting');
	await page.click('#reload'); await page.waitForSelector('[data-addnew*="2026-12-20_0900"]', { timeout: 60000 });
	await page.click('[data-addnew*="2026-12-20_0900"]'); await page.waitForSelector('#only'); await page.click('#ok'); await page.waitForSelector('#picked');
	ok(/1 row will be added/.test(await page.textContent('#sheet-body')), 'a newer table of the run brings only its later article');
	await page.click('#ok'); await page.waitForSelector('#dois'); await page.click('#ok');
	p = await plan();
	const three = csvRows(added);
	ok(p.title === 'Done' && three.length === 4 && JSON.stringify(three.slice(0, 3)) === JSON.stringify(two), 'it is added to the table of the run, whose rows stay as they were');
	const ids = fs.readFileSync(path.join(REPO, 'meta/row_ids.csv'), 'utf8').split('\n').filter((l) => l.includes('potassium_testcause_20261220-0900'));
	ok(ids.length === 3 && ids.every((l) => l.includes(',active,')), 'no permanent row id was retired or given twice');
}

// ---------------------------------------------------------------- import: new analyte, with screening
await nav('archive');
await page.click('[data-import$="magnesium__hemolysis/2026-11-27_1000__APS-4"]'); await page.waitForSelector('#an');
ok((await page.inputValue('#an')) === '__new__', 'an unknown analyte opens the new-analyte form');
await page.click('#ok');
ok(alerts.some((a) => /Please fill in/.test(a)), 'the form asks for the missing fields instead of guessing');
await page.fill('#folder', 'magnesium_serum'); await page.fill('#prefix', 'mg'); await page.fill('#system', 'Serum');
await page.fill('#kind', 'Substance concentration'); await page.fill('#unit', 'mmol/L');
await page.fill('#key', 'hemolysis'); await page.fill('#concept', 'hemolysis'); await page.fill('#cname', 'Hemolysis');
await page.click('#ok'); await page.waitForSelector('[data-auto]');
const sheet = await page.textContent('#sheet-body');
ok(/14 rows/.test(sheet) && /6<\/strong>|6 rejected/.test(await page.innerHTML('#sheet-body')), 'screening the run: 14 rows, 6 rejected');
for (const c of ['Criterion 1', 'Criterion 3', 'Criterion 8', 'Criterion 17', 'Criterion 21', 'Criterion 22']) ok(sheet.includes(c), `the screening reports ${c.toLowerCase()}`);
ok(/animal origin \("rat"\)/.test(sheet) && /defined in serum[^.]*the specimen is plasma/.test(sheet), 'the animal study and the wrong specimen are explained in words');
rj0 = rejected().length;
const analytes0 = (await DB()).length;          // the database grows over time: count from what is there
await page.click('#ok');
p = await plan();
ok(p.title === 'Done' && csvRows('magnesium_serum/database/magnesium_hemolysis_20261127-1000_APS4_extraction_table.csv').length === 9, 'the 8 rows that pass are in the database folder');
ok(rejected().length === rj0 + 6, 'the 6 rejected rows are archived');
db = await DB();
ok(db.length === analytes0 + 1 && db.some((a) => a.folder === 'magnesium_serum' && a.aps === 4), 'the new analyte is in the database with the APS of the run');
ok((await page.textContent('#n-archive')) === '', 'nothing is left to import');

// ---------------------------------------------------------------- analyte and cause management
await nav('database'); await page.click('[data-analyte="magnesium_serum"]');
await page.click('#edit-an');
await page.fill('#e-system', 'Plasma or blood');
await page.waitForFunction(() => /accepts plasma, whole blood; rejects serum/.test(document.querySelector('#e-system-hint')?.textContent || ''), null, { timeout: 15000 });
ok(true, 'the form says what a system accepts and rejects while it is typed');
await page.fill('#e-system', 'Serum');
await page.fill('#e-aps', '5'); await page.fill('#e-unit', 'mmol/L (mg/dL)'); await page.click('#ok');
p = await plan();
let reg = fs.readFileSync(path.join(REPO, 'scripts/registry.py'), 'utf8');
ok(p.title === 'Done' && /recomputed/.test(p.text) && /aps_percent=5\.0/.test(reg) && /unit="mmol\/L \(mg\/dL\)"/.test(reg), 'editing an analyte changes APS and unit in the registry, after a warning about the verdicts');
await page.waitForSelector('[data-cause="hemolysis"]'); await page.click('[data-cause="hemolysis"]');
await page.fill('#c-name', 'Hemolysis (free haemoglobin)'); await page.click('#ok');
p = await plan();
ok(p.title === 'Done' && /"hemolysis": \("Hemolysis \(free haemoglobin\)", "hemolysis"\)/.test(fs.readFileSync(path.join(REPO, 'scripts/registry.py'), 'utf8')), 'renaming a cause changes its name and keeps its id');

// first the table the repeated search added: the cause stays, because another table uses it, and the run is waiting again
await openTable('potassium_serum', 'potassium_testcause_20261220-0900_APS0.4_extraction_table.csv');
await page.click('#deltable'); p = await plan();
ok(p.title === 'Done' && /test_cause/.test(fs.readFileSync(path.join(REPO, 'scripts/registry.py'), 'utf8')), 'deleting one of two tables of a cause keeps the cause');
await nav('archive'); await page.click('#reload');
await page.waitForSelector('[data-addnew*="2026-12-20_0900"]', { timeout: 60000 });
ok(true, 'a run whose added table was deleted is offered again');
await openTable('potassium_serum', 'potassium_testcause_20261127-1100_APS0.4_extraction_table.csv');
await page.click('#deltable');
p = await plan();
reg = fs.readFileSync(path.join(REPO, 'scripts/registry.py'), 'utf8');
ok(p.title === 'Done' && !fs.existsSync(path.join(REPO, 'potassium_serum/database/potassium_testcause_20261127-1100_APS0.4_extraction_table.csv')) && !/test_cause/.test(reg), 'deleting a table removes the file, its registration and the cause nothing else uses');

await nav('database'); await page.click('[data-analyte="magnesium_serum"]'); await page.click('#del-an');
p = await plan();
ok(p.title === 'Done' && !fs.existsSync(path.join(REPO, 'magnesium_serum')) && !/magnesium_serum/.test(fs.readFileSync(path.join(REPO, 'scripts/registry.py'), 'utf8')), 'deleting an analyte removes its folder and all its registry entries');
ok((await DB()).length === analytes0 && clean(), 'the database is back to the analytes it had and the working tree is clean');

// ---------------------------------------------------------------- publish, pull, discard
ok(origin('rev-parse', 'main') !== head(), 'before publishing, GitHub does not have the local changes');
await nav('changes');
ok((await page.$$('.list .item')).length > 0, 'the unpublished changes are listed');
await page.click('#pub');
p = await plan();
ok(p.title === 'Done' && origin('rev-parse', 'main') === head(), 'publishing sends every local change to GitHub');
s = await page.evaluate(() => S);
ok(s.unpublished.commits.length === 0 && s.local.rows === s.github.rows, 'after publishing the two places agree');

// someone else changes GitHub
const other = fs.mkdtempSync(path.join(path.dirname(REPO), 'other-'));
execFileSync('git', ['clone', '-q', ORIGIN, other]);
fs.appendFileSync(path.join(other, 'CHANGELOG.md'), '\nremote change\n');
execFileSync('git', ['-c', 'user.name=o', '-c', 'user.email=o@example.invalid', 'commit', '-qam', 'remote change'], { cwd: other });
execFileSync('git', ['push', '-q'], { cwd: other, stdio: 'ignore' });
await nav('overview'); await page.click('#reload'); await page.waitForSelector('#pull', { timeout: 60000 });
await page.click('#pull');
p = await plan();
ok(p.title === 'Done' && head() === origin('rev-parse', 'main'), '"Update this Mac" brings a change from GitHub');

// a local change, then discard
await openTable(small.analyte, small.file);
await page.click('td.cell[data-row="1"][data-col="25"]'); await page.fill('#val', 'to be discarded'); await page.click('#ok'); await page.click('#save');
p = await plan();
ok(p.title === 'Done' && head() !== origin('rev-parse', 'main'), 'a new local change is saved');
await nav('changes'); await page.click('#discard');
p = await plan();
ok(p.title === 'Done' && head() === origin('rev-parse', 'main') && clean(), 'discarding returns this Mac to exactly what is on GitHub');

// ---------------------------------------------------------------- undo the last change, bring back what was discarded
await page.waitForSelector('[data-restore]', { timeout: 30000 });
await page.click('[data-restore]');
p = await plan();
ok(p.title === 'Done' && csvRows(`${small.analyte}/database/${small.file}`)[1][25] === 'to be discarded' && clean(), 'what was discarded can be brought back');
await page.click('#undo-last');
p = await plan();
ok(/taken back/.test(p.text) && p.title === 'Done' && head() === origin('rev-parse', 'main') && clean(), 'the last change can be undone by itself');

}
if (mode === 'lists') {
// ---------------------------------------------------------------- unsaved changes, finding, sorting, the keyboard
{
	const big = (await DB()).flatMap((a) => a.tables.map((t) => ({ ...t, analyte: a.folder }))).sort((x, y) => y.rows - x.rows)[0];
	await openTable(big.analyte, big.file);
	await page.focus('td.cell[tabindex="0"]');
	await page.keyboard.press('ArrowDown'); await page.keyboard.press('ArrowRight');
	const at = await page.evaluate(() => [document.activeElement.dataset.row, document.activeElement.dataset.col].join());
	await page.keyboard.press('Enter'); await page.waitForSelector('#val');
	ok(at === '2,1' && (await page.$$('td.cell[tabindex="0"]')).length === 1, 'the cells are reached with the arrow keys and opened with Enter');
	await page.fill('#val', 'typed, not saved'); await page.click('#ok');
	ok((await page.evaluate(() => document.activeElement?.dataset?.row)) === '2', 'after a change the same cell has the focus');
	await page.evaluate(() => { document.querySelector('.grid-wrap').scrollTop = 900; });
	await page.check('[data-del="60"]');
	ok((await page.evaluate(() => document.querySelector('.grid-wrap').scrollTop)) > 800, 'ticking a row keeps the place in the table');
	await page.click('#add'); await page.fill('#f1', 'draft row'); await page.click('#ok');
	await page.click('[data-editadd="0"]'); ok((await page.inputValue('#f1')) === 'draft row', 'a new row can be changed before it is saved');
	await page.fill('#f1', 'draft row, corrected'); await page.click('#ok');
	await nav('overview'); await page.reload(); await page.waitForSelector('[data-draft]');
	ok(/3 changes in/.test(await page.textContent('#main')), 'unsaved changes are named in the overview, also after the page was loaded again');
	await page.click('[data-draft]'); await page.waitForSelector('#draft-note');
	ok(/1 changed · 1 to delete · 1 to add/.test(await page.textContent('.bar')) && (await page.textContent('td.cell[data-row="2"][data-col="1"]')) === 'typed, not saved', 'opening the table brings them back');
	await page.click('#save'); await page.waitForSelector('#go'); ok(!(await page.$('#back-to-form')), 'they can be reviewed as before');
	await page.click('#sheet-body [data-close]');
	await page.click('#drop'); await page.waitForSelector('#undo');
	await page.click('#undo'); ok(/1 changed · 1 to delete · 1 to add/.test(await page.textContent('.bar')), 'dropping them can be undone');
	await page.click('#drop');
	await page.fill('#t-find', 'zzzz-nothing'); ok(/No row matches/.test(await page.textContent('#main')), 'rows are found by their words');
	await page.fill('#t-find', ''); await page.click('[data-sort="1"]');
	const col = await page.$$eval('td.cell[data-col="1"]', (els) => els.slice(0, 40).map((e) => e.textContent));
	ok((await page.getAttribute('th[aria-sort="ascending"]', 'aria-sort')) === 'ascending' && col.length === 40, 'a column can be sorted');
	const id = await page.evaluate(() => T.row_ids[129]);
	await nav('database'); await page.fill('#row-id', id); await page.click('#goto button'); await page.waitForSelector('tr.marked');
	ok((await page.textContent('tr.marked td.pin')).trim() === '0130', 'a row is opened by its id');
	await nav('database'); await page.fill('#db-find', 'hemoly');
	ok((await page.$$eval('[data-table]', (els) => els.filter((e) => !e.hidden && e.offsetParent).length)) > 0, 'tables are found by their interferent');
	ok(clean() && head() === origin('rev-parse', 'main'), 'none of this changed the database');
}

// ---------------------------------------------------------------- a form survives an error and a step back; several runs at once
{
	const A = process.env.MANAGER_TEST_ARCHIVE;
	const base = csvRowsOf(`${A}/potassium__testcause/2026-11-27_1100__APS-0.4/04_extraction/potassium_testcause_20261127-1100_APS0.4_extraction_table.csv`);
	const cell = (v) => (/[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
	const make = (slug, name, edit) => {
		const dir = `${A}/potassium__${slug}/2026-12-21_0900__APS-0.4`;
		fs.mkdirSync(`${dir}/04_extraction`, { recursive: true });
		fs.writeFileSync(`${dir}/00_parameters.json`, JSON.stringify({ run_id: `potassium_${slug}_20261221-0900_APS0.4`, analyte: 'Potassium', interferent: name, aps: { text: '%0.4', percent: 0.4 }, created: '2026-12-21T09:00:00+03:00', folder: { topic: `potassium__${slug}` } }));
		const rows = [base[0], ...base.slice(1, 4).map((r) => { const x = [...r]; x[base[0].indexOf('Baseline analyte concentration')] += ` (${slug})`; return x; })];
		edit?.(rows, base[0]);
		fs.writeFileSync(`${dir}/04_extraction/potassium_${slug}_20261221-0900_APS0.4_extraction_table.csv`, rows.map((r) => r.map(cell).join(',')).join('\n') + '\n');
		return dir;
	};
	make('alpha', 'alpha cause'); make('beta', 'beta cause');
	make('partly', 'partly cause', (rows, h) => { rows[2][h.indexOf('Study design appropriate?')] = 'Partly'; });
	make('truth', 'diet', (rows, h) => { for (const r of rows.slice(1)) r[h.indexOf('Notes')] = 'In vivo drug effect (not in vitro analytical interference)'; });
	make('none', 'no such cause', (rows) => rows.splice(1));
	await nav('archive'); await page.click('#reload'); await page.waitForSelector('[data-import*="potassium__partly"]', { timeout: 60000 });
	ok(/no such cause[^]*Searched, no evidence found/.test(await page.textContent('#main')), 'a search that found nothing is listed as that');
	await page.fill('#a-find', 'beta'); ok((await page.$$eval('.item', (els) => els.filter((e) => !e.hidden).length)) === 1, 'the runs can be sifted by name');
	await page.fill('#a-find', '');
	await page.click('[data-import*="potassium__partly"]'); await page.waitForSelector('#problems');
	ok(/Row 2/.test(await page.textContent('#problems')) && /Study design appropriate/.test(await page.textContent('#problems')), 'a cell the database cannot read is named in the import form');
	await page.fill('#cname', 'Partly cause'); await page.fill('#concept', 'partly_cause'); await page.click('#ok'); await page.waitForSelector('#dois'); await page.click('#ok');
	await page.waitForSelector('.sheet-error');
	ok(/cannot be done/.test(await page.textContent('.sheet-error')) && !!(await page.$('#dois')), 'an import that is refused says why, with the screening still open');
	await page.click('#back-to-form');
	ok((await page.inputValue('#cname')) === 'Partly cause', 'Back returns to the form as it was filled in');
	await page.selectOption('#fix0', 'Partially appropriate'); await page.click('#ok'); await page.waitForSelector('#dois'); await page.click('#ok');
	await page.waitForSelector('#go'); await page.click('#back-to-form'); await page.waitForSelector('#dois'); await page.click('#ok');
	p = await plan();
	const done = csvRows('potassium_serum/database/potassium_partly_20261221-0900_APS0.4_extraction_table.csv');
	ok(p.title === 'Done' && done[2][done[0].indexOf('Study design appropriate?')] === 'Partially appropriate', 'with the correction the run is imported, and the corrected value is stored');
	const h1 = head();
	await nav('archive'); await page.click('[data-import*="potassium__truth"]'); await page.waitForSelector('#cname');
	await page.fill('#cname', 'Diet'); await page.fill('#concept', 'diet'); await page.click('#ok'); await page.waitForSelector('#aside');
	ok(/Criterion 10/.test(await page.textContent('#sheet-body')) && /true change of the level|No row of this run passes/.test(await page.textContent('#aside-note')), 'a run about true changes of the level is rejected by criterion 10');
	await page.click('#ok'); await page.waitForSelector('.sheet-error');
	ok(/nothing to import/.test(await page.textContent('.sheet-error')), 'with no row left the import does not start');
	await page.click('#aside'); await page.waitForSelector('#undo');
	await page.waitForFunction(() => /All rows rejected/.test([...document.querySelectorAll('.item')].find((e) => /truth/.test(e.dataset.words || e.textContent))?.textContent || ''), null, { timeout: 60000 });
	ok(!(await page.$('[data-import*="potassium__truth"]')) && head() === h1 && clean(), 'Import nothing takes the run off the waiting list and changes no data');
	await page.click('#undo'); await page.waitForSelector('[data-import*="potassium__truth"]', { timeout: 60000 });
	await page.click('#several'); await page.waitForFunction(() => /every row is rejected/.test(document.querySelector('#sheet-body')?.textContent || ''), null, { timeout: 60000 });
	ok(/every row is rejected by an automatic criterion \(out of scope\)/.test(await page.textContent('#sheet-body')), 'importing several runs leaves such a run to the user');
	await page.waitForSelector('[data-pick]', { timeout: 60000 });
	for (const el of await page.$$('[data-pick]')) if (!/alpha|beta/.test(await el.evaluate((e) => e.closest('.srow').textContent))) await el.uncheck();
	await page.click('#ok');
	p = await plan();
	ok(/Import 2 runs/.test(p.text) && p.title === 'Done' && git('rev-list', '--count', `${h1}..HEAD`) === '1' && fs.existsSync(path.join(REPO, 'potassium_serum/database/potassium_alpha_20261221-0900_APS0.4_extraction_table.csv')) && clean(), 'two runs are imported with one review and one commit');
	await nav('screening'); await page.waitForSelector('[data-check]', { timeout: 60000 });
	ok(/Screened 20/.test(await page.textContent('#screened-at')), 'the screening says when it was made');
	await page.click('[data-check]'); await page.waitForSelector('[data-openrow]');
	await page.click('[data-openrow]'); await page.waitForSelector('tr.marked');
	ok(!!(await page.$('#b0')), 'a finding of the content report opens its row');
}
}
if (mode === 'sessions') {
// ---------------------------------------------------------------- research: start, follow, finish, stop
// (Claude Code is replaced by manager/tests/fake_claude.py, which writes a run into the test archive)
// signed out: the section says so, refuses to start, and signs in from here
fs.writeFileSync(process.env.MANAGER_TEST_SIGNED_OUT, '');
await new Promise((r) => setTimeout(r, 21000));            // the manager asks Claude Code again after 20 s
await nav('research');
ok(/Claude Code is not signed in/.test(await page.textContent('.checks')) && !!(await page.$('[data-signin]')), 'when Claude Code is signed out, the Research section says so and offers to sign in');
await page.click('[data-signin]');
await page.waitForFunction(() => /Claude Code is signed in/.test(document.querySelector('.checks')?.textContent || ''), null, { timeout: 20000 });
ok(!fs.existsSync(process.env.MANAGER_TEST_SIGNED_OUT), 'Sign in starts Claude Code\'s own sign-in, and the section shows the result by itself');
// the stand-in for Firefox answers the queue again (the wait above made its last answer older than three minutes)
fs.writeFileSync(`${process.env.MANAGER_TEST_ARCHIVE}/_system/extension_status.json`, JSON.stringify({ last_poll: new Date().toISOString(), converter: { ready: true } }));
await nav('discovery');
await nav('research');
ok((await page.$$('.checks .dot.warn')).length === 0, 'the Research section reports that everything it needs is in place');
await page.click('#start'); await page.waitForSelector('#sheet-body [data-close]');
ok(/Please give the analyte/.test(await page.textContent('#sheet-body')), 'a search cannot start without analyte, interferent and APS');
await page.click('#sheet-body [data-close]');
// the model list comes from Claude Code; which models work is learned by asking each one
let opts = await page.$$eval('#r-model option', (els) => els.map((e) => ({ v: e.value, t: e.textContent, d: e.disabled })));
ok(opts.some((o) => o.v === '') && opts.some((o) => o.v === 'claude-test-9-1') && opts.every((o) => !o.d), 'the model list shows the default and every specific model, all selectable before a check');
await page.fill('#r-an', 'Potassium');
await page.click('#check-models'); await page.click('#go-check');
await page.waitForFunction(() => /Availability checked/.test(document.querySelector('#model-box')?.textContent || ''), null, { timeout: 60000 });
opts = await page.$$eval('#r-model option', (els) => els.map((e) => ({ v: e.value, t: e.textContent, d: e.disabled })));
ok(opts.find((o) => o.v === 'claude-bad-1').d && /not available/.test(opts.find((o) => o.v === 'claude-bad-1').t) && /✓/.test(opts.find((o) => o.v === 'claude-test-9-1').t), 'after the check, a model that does not answer is marked and cannot be chosen; the others are marked as working');
ok((await page.inputValue('#r-an')) === 'Potassium', 'checking the models does not disturb what was typed in the form');
await page.fill('#r-in', 'research stub'); await page.fill('#r-aps', '%0.4'); await page.selectOption('#r-model', 'claude-test-9-1');
ok((await page.$$eval('#r-effort option', (els) => els.map((e) => e.value))).join() === ',low,medium,high,xhigh,max', 'the Research form offers the default and the five effort levels');
await page.selectOption('#r-effort', 'xhigh');
await page.click('#start');
p = await plan({ confirm: false });
ok(/Model: claude-test-9-1/.test(p.text) && /Effort: Extra high/.test(p.text), 'the Research plan names the chosen model and effort');
ok((await page.inputValue('#r-effort')) === 'xhigh', 'cancelling keeps the chosen effort');
ok(/uses your own Claude account/.test(p.text) && /run in a sandbox/.test(p.text) && /not touched/.test(p.text), 'the plan explains the usage, the permissions and that the database is not touched');
ok((await page.inputValue('#r-an')) === 'Potassium', 'cancelling keeps what was typed');
await page.click('#start');
p = await plan();
ok(p.title === 'Done', 'confirming starts the session');
await page.waitForFunction(() => document.querySelector('.session')?.dataset.state === 'done', null, { timeout: 60000 });
const live = await page.textContent('.session .live');
ok(/Started with effort xhigh/.test(live) && /model claude-test-9-1 · effort extra high/.test(await page.textContent('#main')), 'the research session is started with the chosen effort, and the session line shows model and effort');
ok(/pubmed_search/.test(live) && /Table ready/.test(live), 'the steps and messages of the session are shown');
ok(/Literature search: completed/.test(await page.textContent('.steps')) && /2 of 3/.test(await page.textContent('.steps')), 'the stages of the run are shown from the archive');
ok(/5-hour window/.test(await page.textContent('#usage')) && /30 % used · resets/.test(await page.textContent('#usage')) && /87 % used/.test(await page.textContent('#usage')) && (await page.$$('#usage .meter.high')).length === 1, 'the plan usage that the session reported is shown for both windows, a nearly full one marked');
ok(/% of the steps done/.test(await page.textContent('.session .completion')) && /Full texts: 2 of 3/.test(await page.textContent('.session .completion')) && /✓ Literature search/.test(await page.textContent('.session .completion')), 'the completion of the run is counted in the stages of the pipeline');
await page.click('.session [data-toarchive]');
await page.waitForFunction(() => document.querySelector('#main h1')?.textContent === 'New from archive', null, { timeout: 60000 });
ok((await page.$$('[data-import*="potassium__research-stub"]')).length === 1, 'the finished run appears under "New from archive", ready to import');
ok(clean() && head() === origin('rev-parse', 'main'), 'the research changed nothing in the database');

// two of its three full texts did not arrive: they can be tried again
{
	const topic = `${process.env.MANAGER_TEST_ARCHIVE}/potassium__research-stub`;
	const dir = `${topic}/${fs.readdirSync(topic)[0]}/02_fulltext`;
	fs.mkdirSync(`${dir}/pdf`, { recursive: true });
	fs.writeFileSync(`${dir}/download_summary.json`, JSON.stringify([{ row: 2, label: 'Here', doi: '10.1/a', status: 'downloaded' }, { row: 3, label: 'Robot check article', doi: '10.1/b', status: 'failed' }, { row: 4, label: 'Other', doi: '10.1/c', status: 'failed' }]));
}
await page.reload(); await nav('research');
await page.waitForSelector('#past', { timeout: 30000 });
ok(/Try the 2 missing full texts again/.test(await page.textContent('#main')) && /1 of 3 full texts/.test(await page.textContent('#past')), 'a run with missing full texts offers to try them again, in the session and in the list of past searches');
await page.click('.session [data-refetch]');
p = await plan();
ok(/Robot check article/.test(p.text) && !/Here/.test(p.text) && p.title === 'Done', 'the plan lists the missing articles, and confirming queues them');
await page.waitForSelector('[data-session] .refetch-note', { timeout: 30000 });
ok(/being fetched since|tried again/.test(await page.textContent('[data-session] .refetch-note')), 'the section shows that they are being fetched');
await page.fill('#past-find', 'research stub');
ok((await page.$$eval('[data-past]', (els) => els.filter((e) => !e.hidden).length)) === 1 && (await page.$$('[data-past]')).length > 1, 'the past searches can be sifted by name');
await page.click('[data-past]:not([hidden]) [data-again]');
await page.waitForSelector('#p-model');
ok((await page.inputValue('#p-model')) === 'claude-test-9-1' && (await page.inputValue('#p-effort')) === 'xhigh', 'Search again starts from the model and effort the run had');
await page.selectOption('#p-effort', 'low');
await page.waitForFunction(() => /Effort: Low/.test(document.querySelector('#plan-lines').textContent) && !document.querySelector('#go').disabled);
p = await plan({ confirm: false });
ok(/Analyte: Potassium/.test(p.text) && /Interferent: research stub/.test(p.text) && /%0\.4/.test(p.text) && /This repeats the search potassium_research-stub/.test(p.text), 'Search again plans the same search as a new run, and starts nothing before it is confirmed');
// a full text the user opened by hand has just arrived: the manager waits for more, the user need not
{
	const topic = `${process.env.MANAGER_TEST_ARCHIVE}/potassium__research-stub`;
	const dir = `${topic}/${fs.readdirSync(topic)[0]}/02_fulltext`;
	fs.writeFileSync(`${dir}/pdf/late.pdf`, '%PDF'); const t = new Date(Date.now() + 2000); fs.utimesSync(`${dir}/pdf/late.pdf`, t, t);
	const list = JSON.parse(fs.readFileSync(`${dir}/download_summary.json`)); Object.assign(list[1], { status: 'downloaded', source: 'opened by you', filename: 'late.pdf' });
	fs.writeFileSync(`${dir}/download_summary.json`, JSON.stringify(list));
}
await page.reload(); await nav('research'); await page.waitForSelector('[data-now]', { timeout: 30000 });
ok(/1 full text you opened yourself arrived.*in about \d min/.test(await page.textContent('.auto-note')), 'the section says when the manager will continue the run by itself');
await page.click('[data-now]');
await page.waitForFunction(() => /Continuing potassium_research-stub/.test(document.querySelector('.session')?.textContent), null, { timeout: 30000 });
await page.waitForFunction(() => document.querySelector('.session')?.dataset.state === 'done', null, { timeout: 60000 });
ok(true, 'Continue now starts the session at once');
ok(clean(), 'neither changed the database');

await nav('research');
await page.fill('#r-an', 'Potassium'); await page.fill('#r-in', 'slow'); await page.fill('#r-aps', '%0.4');
await page.route('**/api/research', async (route) => { await new Promise((r) => setTimeout(r, 1500)); await route.continue(); });
await page.click('#start'); await plan();
await page.fill('#r-in', 'typed at once');
await page.waitForSelector('[data-stop]', { timeout: 30000 });
await page.unroute('**/api/research');
ok((await page.inputValue('#r-in')) === 'typed at once' && (await page.inputValue('#r-an')) === '', 'after a start the form is empty, and what is typed for the next search while the page refreshes is kept');
ok((await page.textContent('#n-research')) === '1' && !!(await page.$('#start')) && /9 more can run beside the running session/.test(await page.textContent('#more-note')), 'while a session runs, the section shows it and offers another search beside it');
await page.fill('#r-an', 'Potassium'); await page.fill('#r-in', 'Slow'); await page.fill('#r-aps', '%0.4'); await page.click('#start');
await page.waitForFunction(() => /cannot be done/.test(document.querySelector('#sheet-body')?.textContent || ''), null, { timeout: 30000 });
ok(/already searching for Potassium · Slow/.test(await page.textContent('#sheet-body')), 'the same search cannot run twice at the same time');
await page.click('#sheet-body [data-close]');
await page.fill('#r-in', 'slow second'); await page.click('#start');
p = await plan();
ok(/1 other research session is running/.test(p.text) && /cannot write into another run/.test(p.text) && p.title === 'Done', 'the plan of a second search says what the sessions share and what they do not');
await page.waitForFunction(() => document.querySelectorAll('.session[data-state=running]').length === 2, null, { timeout: 30000 });
ok((await page.textContent('#n-research')) === '2' && /2 of at most 10 running/.test(await page.textContent('#running-note')), 'both are shown, each with its own steps');
await page.click('#past-find'); await page.keyboard.type('pota'); await page.waitForTimeout(5000); await page.keyboard.type('ssium');
ok((await page.inputValue('#past-find')) === 'potassium' && (await page.$$('[data-again]')).length > 0, 'the past searches stay in view meanwhile; a refresh does not disturb typing there');
await page.fill('#past-find', '');
await page.click('.session:has-text("slow second") [data-stop]');
p = await plan();
await page.waitForFunction(() => document.querySelectorAll('.session[data-state=stopped]').length === 1, null, { timeout: 30000 });
ok(/slow second/.test(p.text) && (await page.$$('.session[data-state=running]')).length === 1, 'stopping one session leaves the other one running');
await page.click('.session[data-state=stopped] [data-remove]');
await page.waitForFunction(() => !document.querySelector('.session[data-state=stopped]'), null, { timeout: 30000 });
await page.click('#undo'); await page.waitForSelector('.session[data-state=stopped]', { timeout: 30000 });
ok(true, 'taking a session off the list can be undone');
await page.click('.session[data-state=stopped] [data-remove]');
await page.waitForFunction(() => !document.querySelector('.session[data-state=stopped]'), null, { timeout: 30000 });
{
	// one answer that does not come neither stops the updates nor empties the form
	await page.fill('#r-an', 'kept'); await page.click('h1');
	let failed = 0;
	await page.route('**/api/research', (route) => (failed++ ? route.continue() : route.abort()));
	await page.waitForSelector('#rs-lost', { timeout: 20000 });
	ok((await page.inputValue('#r-an')) === 'kept', 'an update that does not arrive leaves the section and the form as they are');
	await page.waitForFunction(() => !document.querySelector('#rs-lost'), null, { timeout: 20000 });
	await page.unroute('**/api/research');
	ok((await page.inputValue('#r-an')) === 'kept' && !!(await page.$('.session[data-state=running]')), 'the next one is shown again');
	await page.fill('#r-an', '');
	errors.splice(0, errors.length, ...errors.filter((e) => !/ERR_FAILED/.test(e)));
}
await page.click('[data-stop]');
p = await plan();
await page.waitForFunction(() => document.querySelector('.session')?.dataset.state === 'stopped', null, { timeout: 30000 });
ok(p.title === 'Done' && !!(await page.$('#start')), 'the session can be stopped, after which a new search can be started');

}
if (mode === 'discovery') {
await nav('research'); await page.waitForSelector('#r-an'); await page.fill('#r-an', 'typed here');
// ---------------------------------------------------------------- literature screening: start, follow, download, continue, stop, delete
// (Claude Code is fake_claude.py and the skill is tests/fake_skill; nothing is searched)
const DL = process.env.MANAGER_TEST_DOWNLOADS;
const TRASH = process.env.MANAGER_TEST_TRASH;
const finished = (name, word) => page.waitForFunction(([n, w]) => document.querySelector('#run h2')?.textContent === `${n}: ${w}`, [name, word], { timeout: 60000 });
await nav('discovery');
await page.waitForFunction(() => document.querySelector('#main h1')?.textContent === 'Literature screening');
ok((await page.$$('.checks .dot.warn')).length === 0 && (await page.$$('.checks li')).length === 3, 'the Literature screening section reports Claude Code, its sign-in and the skill as in place');
ok((await page.inputValue('#d-an')) === '', 'what was typed in the Research form is not carried into this form');
await page.click('#d-start'); await page.waitForSelector('#sheet-body [data-close]');
ok(/Please give the analyte/.test(await page.textContent('#sheet-body')), 'a screening cannot start without an analyte');
await page.click('#sheet-body [data-close]');
await page.fill('#d-an', 'Testosterone'); await page.fill('#d-no', 'serum only');
await page.click('#d-start'); await page.waitForSelector('#sheet-body [data-close]');
ok(/Please choose Fast search or Deep search/.test(await page.textContent('#sheet-body')), 'the kind of search has to be chosen; neither is taken silently');
await page.click('#sheet-body [data-close]');
await page.check('input[name=d-mode][value=quick]');
ok((await page.$$eval('#r-effort option', (els) => els.map((e) => e.value))).join() === ',low,medium,high,xhigh,max' && (await page.inputValue('#r-effort')) === '' && (await page.$('#r-model')), 'the screening form offers model and effort, with the default chosen and nothing carried over from Research');
await page.selectOption('#r-effort', 'low');
await page.click('#d-start');
p = await plan({ confirm: false });
ok(/Model: the default of your Claude Code settings/.test(p.text) && /Effort: Low/.test(p.text), 'the screening plan names the model and the effort');
ok(/Analyte: Testosterone/.test(p.text) && /Search: Fast search/.test(p.text) && /serum only/.test(p.text) && /uses your own Claude account/.test(p.text) && /not touched/.test(p.text), 'the plan names the analyte, the kind of search, the usage and that the database is not touched');
ok((await page.inputValue('#d-an')) === 'Testosterone' && (await page.isChecked('input[name=d-mode][value=quick]')), 'cancelling keeps the form');
await page.click('#d-start');
p = await plan();
ok(p.title === 'Done', 'confirming starts the screening');
await finished('Testosterone', 'finished');
ok(await page.evaluate(() => { const y = (q) => document.querySelector(q).getBoundingClientRect().top; return y('#d-start') < y('#d-runs') && y('#d-runs') < y('#run'); }), 'the new-search form is at the top, the earlier searches under it, and the search that is shown below them');
ok(/Started with effort low/.test(await page.textContent('#live')) && /model default · effort low/.test(await page.textContent('#run')), 'the screening session is started with the chosen effort, and the run line shows model and effort');
let stats = await page.textContent('#d-stats');
ok(/PubMed queries: 2/.test(stats) && /Crossref queries: 1/.test(stats) && /Round: 2/.test(stats) && /Unique works: 45/.test(stats) && /Interferents: 3/.test(stats) && /Evidence rows: 4/.test(stats), 'the progress figures come from the working files of the search');
let inv = await page.$$eval('#inventory tbody tr', (trs) => trs.map((tr) => [...tr.children].map((td) => td.textContent)));
ok(inv.length === 6 && inv[0][0] === 'PRE-TUBE' && inv[3][0] === 'Hemolysis' && inv[3][2] === '↑, ↔' && inv[3][4] === '2', 'the interference list is shown by category, with directions and the number of sources');
ok(/Coverage check: passed/.test(await page.textContent('#run')) && /Table check: passed/.test(await page.textContent('#run')), 'the two checks of the skill are run on the result and shown');
ok(/^100 % of the steps done/.test((await page.textContent('#completion')).trim()) && /Confirming round/.test(await page.textContent('#completion')), 'a finished search is complete; a fast search counts its confirming round');
ok(/30 % used/.test(await page.textContent('#usage')) && /It is updated only while a session runs/.test(await page.textContent('#usage')), 'the plan usage is shown with a note on how current it is');
await page.click('details[data-k=log] summary');
ok(/led-pubmed__pubmed_search/.test(await page.textContent('#live')) && /Report ready/.test(await page.textContent('#live')), 'the steps and messages of the session can be read');
for (const kind of ['xlsx', 'inventory_csv', 'evidence_csv', 'report']) {
	await page.click(`[data-export=${kind}]`);
	await page.waitForFunction(() => /^Saved to downloads: /.test(document.querySelector('#d-msg').textContent) && !document.querySelector('[data-export][disabled]'));
}
let files = fs.readdirSync(DL).sort();
ok(files.length === 4 && files.every((f) => /^testosterone_interferences_fast_\d{8}/.test(f)), `the four files are saved to Downloads under telling names (${files.join(', ')})`);
const read = (suffix) => fs.readFileSync(path.join(DL, files.find((f) => f.endsWith(suffix))));
ok(read('.xlsx').subarray(0, 2).toString() === 'PK' && read('.xlsx').length > 3000, 'the Excel file is a workbook');
const list = read('_list.csv').toString('utf8');
ok(list.startsWith('﻿Interferent,Category,Testing phase,Direction(s) reported,Methods/platforms affected,No. of sources,Citations,PMIDs,DOIs') && /Hemolysis,END-HEMOLYSIS,preanalytical,"↑, ↔",/.test(list) && /Able A, Baker B\. .* \|\| Clark C\./.test(list), 'the interference list CSV has one line per interferent with its citations, PMIDs and DOIs');
const evid = read('_evidence.csv').toString('utf8');
ok(evid.split('\n').filter(Boolean).length === 5 && evid.includes('"immunoassay, ""Platform A"""') && evid.includes('10.1000/test.2'), 'the evidence CSV has every row of the table, quoted correctly');
await page.click('[data-export=xlsx]');
await page.waitForFunction(() => / \(2\)\.xlsx$/.test(document.querySelector('#d-msg').textContent));
ok(fs.readdirSync(DL).length === 5, 'saving again never overwrites a file in Downloads');

// from the list to Research: one interferent at a time; the list shows what became of each
ok(/starting point, not database evidence/.test(await page.textContent('#d-handover')) && /0 of 3 are in the database/.test(await page.textContent('#d-handover')) && (await page.$$('[data-research]')).length === 3, 'the list says it is a starting point and offers a research for every interferent');
const marks = await page.evaluate(() => {
	const runs = [
		{ analyte: 'Oxygen saturation', interferent: 'Methylene blue', status: 'imported', run: 'r1', topic: 'oxygen-saturation__methylene-blue' },
		{ analyte: 'Oxygen saturation', interferent: 'methylene blue', status: 'new', run: 'r2', topic: 'oxygen-saturation__methylene-blue' },
		{ analyte: 'Potassium', interferent: 'Hemolysis', status: 'imported', run: 'r3', topic: 'potassium__hemolysis' },
		{ analyte: 'sO2', interferent: 'fetal haemoglobin', status: 'no_table', run: 'r4', topic: 'so2__fetal-haemoglobin' }
	];
	runs[3].run_id = 'so2_fetal';
	const m = (entry, analyte = 'oxygen saturation (blood)', active = []) => researchMark(entry, analyte, runs, active);
	return [m({ interferent: 'methylene blue' }), m({ interferent: 'Hemolysis' }), m({ interferent: 'methylene' }),
		m({ interferent: 'fetal hemoglobin (HbF)', handoff: { analyte: 'sO2', interferent: 'Fetal haemoglobin', at: '2026-12-08T10:00+03:00' } }),
		m({ interferent: 'bilirubin', handoff: { analyte: 'Oxygen saturation', interferent: 'Bilirubin', at: '2026-12-08T10:00+03:00' } }),
		m({ interferent: 'fetal haemoglobin' }, 'sO2', ['so2_fetal'])];
});
ok(marks[0].text === '✓ in the database' && marks[0].done && marks[1] === null && marks[2] === null, 'a run in the archive is matched on the same interferent and the same analyte, the imported one first; another analyte or a similar name is not matched');
ok(marks[5].text === 'research running' && marks[3].text === 'research unfinished' && /^research started 12-08 10:00/.test(marks[4].text), 'a research started from the list is found by the names it was given; while its session runs the list says so; before its run exists the list says when it was started');
await page.click('[data-research="Biotin"]');
await page.waitForFunction(() => document.querySelector('#main h1')?.textContent === 'Research' && !!document.querySelector('#from-note'));
ok((await page.inputValue('#r-an')) === 'Testosterone' && (await page.inputValue('#r-in')) === 'Biotin' && (await page.inputValue('#r-aps')) === '' && /From the interference list of Testosterone: Biotin/.test(await page.textContent('#from-note')), 'Research… opens the Research form with the analyte and the interferent filled in; the APS is left to the user');
await page.click('#start'); await page.waitForSelector('#sheet-body [data-close]');
ok(/analytical performance specification/.test(await page.textContent('#sheet-body')), 'the research still cannot start without an APS');
await page.click('#sheet-body [data-close]');
await page.fill('#r-aps', '%5');
await page.click('#start');
p = await plan();
ok(/Taken from the literature screening of Testosterone: "Biotin"/.test(p.text) && p.title === 'Done', 'the plan says which list the interferent was taken from');
await page.waitForFunction(() => document.querySelector('.session')?.dataset.state === 'done' && !document.querySelector('#from-note'), null, { timeout: 60000 });
await nav('discovery');
await page.waitForSelector('#inventory');
const biotin = await page.$eval('[data-research="Biotin"]', (b) => b.closest('td').textContent);
ok(/in the archive, not imported/.test(biotin) && /1 more researched or under way/.test(await page.textContent('#d-handover')) && !/research (unfinished|running|started)/.test(await page.$eval('[data-research="Hemolysis"]', (b) => b.closest('td').textContent)), 'back in the list, that interferent is marked with the state of its run; the others are not');
ok(clean() && head() === origin('rev-parse', 'main'), 'handing an interferent over changed nothing in the database');

await page.click('#research-several'); await page.waitForSelector('[data-pick]');
await page.check('[data-pick="0"]'); await page.check('[data-pick="1"]'); await page.click('#ok');
await page.waitForSelector('.sheet-error');
ok(/analytical performance specification/.test(await page.textContent('.sheet-error')) && (await page.isChecked('[data-pick="1"]')), 'several searches need an APS too; what was picked stays picked');
await page.fill('#s-aps', '%5'); await page.click('#ok');
p = await plan();
ok(/2 searches, each a run of its own/.test(p.text) && /2 start now/.test(p.text) && p.title === 'Done', 'several interferents of a list are started in one step');
await page.waitForFunction(() => document.querySelectorAll('.session[data-state=done]').length >= 3, null, { timeout: 60000 });
await nav('discovery'); await page.waitForSelector('#inventory');

// a fast search is continued as a deep search, in the same folder
await page.click('[data-cont=deep]');
p = await plan();
ok(/it was a fast search so far/.test(p.text) && /not repeated/.test(p.text) && p.title === 'Done', 'a fast search can be continued as a deep search; the plan says that nothing is repeated');
await page.waitForFunction(() => /continued 1×/.test(document.querySelector('#run .caption')?.textContent || '') && /: finished$/.test(document.querySelector('#run h2').textContent), null, { timeout: 60000 });
stats = await page.textContent('#d-stats');
ok(/Deep search/.test(await page.textContent('#run .caption')) && /Interferents: 4/.test(stats) && /Evidence rows: 5/.test(stats) && /Round: 3/.test(stats), 'the continued search shows its larger result');
ok((await page.$$('#d-runs .item')).length === 1 && !(await page.$('[data-cont]')), 'it is still one search, now finished as a deep search');

// a session that ends early (as at a plan limit) keeps what it found and can be continued
await page.fill('#d-an', 'partial'); await page.check('input[name=d-mode][value=deep]');
await page.click('#d-start'); await plan();
await finished('partial', 'ended without a result');
ok(/^20 % of the steps done/.test((await page.textContent('#completion')).trim()) && /Categories searched in both databases: 0 of 3/.test(await page.textContent('#completion')) && /Interferents with their own search in both databases: 0 of 3/.test(await page.textContent('#completion')) && /✓ Evidence table written/.test(await page.textContent('#completion')), 'an unfinished deep search shows how many of its steps are done');
ok(/not complete/.test(await page.textContent('#run')) && !!(await page.$('[data-export=xlsx]')) && !(await page.$('[data-export=report]')) && !!(await page.$('[data-cont=deep]')), 'a search that ended early says so, still offers what it found, and can be continued');
await page.click('[data-cont=deep]'); await plan();
await finished('partial', 'finished');
ok(!!(await page.$('[data-export=report]')), 'after continuing, the search is finished and has its report');

// a session that loses the connection says why, and is continued the same way
await page.fill('#d-an', 'offline'); await page.check('input[name=d-mode][value=quick]');
await page.click('#d-start'); await plan();
await finished('offline', 'ended with an error');
ok(/ended with an error before the search was finished: API Error: Can.t reach the API server/.test(await page.textContent('#run')) && !!(await page.$('[data-cont=quick]')), 'a session that ended with an error shows the error and can be continued');
await page.click('[data-cont=quick]'); await plan();
await finished('offline', 'finished');
await page.click('#d-delete'); await plan();
await page.waitForFunction(() => document.querySelectorAll('#d-runs .item').length === 2);

// a running search: shown, no second start, can be stopped; then deleted
await page.fill('#d-an', 'slow'); await page.check('input[name=d-mode][value=deep]');
await page.click('#d-start'); await plan();
await page.waitForSelector('#d-stop', { timeout: 30000 });
ok((await page.textContent('#n-discovery')) === '1' && !(await page.$('#d-start')) && (await page.$('#d-busy')) && /Searching: slow/.test(await page.textContent('#run h2')), 'while a search runs, the section shows it and offers no second start');
await page.click('#d-runs [data-run*="testosterone"]');
await page.waitForFunction(() => /^Testosterone/.test(document.querySelector('#run h2')?.textContent || ''));
ok(!(await page.$('[data-cont]')) && !!(await page.$('[data-export=xlsx]')), 'an earlier search can be opened and downloaded while another one runs');
await page.click('#d-runs [data-run*="slow"]');
await page.waitForSelector('#d-stop');
await page.click('#d-stop');
p = await plan();
await finished('slow', 'stopped');
ok(p.title === 'Done' && !!(await page.$('#d-start')) && !!(await page.$('[data-cont=deep]')) && !(await page.$('[data-export]')), 'the search can be stopped; it offers to continue and a new search can be started');
await page.click('#d-delete');
p = await plan();
await page.waitForFunction(() => document.querySelectorAll('#d-runs .item').length === 2);
ok(p.title === 'Done' && /moved to the Trash/.test(p.text) && fs.readdirSync(TRASH).length === 2 && fs.readdirSync(TRASH).some((f) => /slow/.test(f)), 'a search is deleted by moving its folder to the Trash, after confirmation');
ok(clean() && head() === origin('rev-parse', 'main'), 'literature screening changed nothing in the database');

}
ok(errors.length === 0, `no JavaScript errors during the whole run (${errors.join(' | ')})`);
await browser.close();
