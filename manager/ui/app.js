/* Interface of the database manager. Plain JavaScript, no dependencies, no network except
   the local back end (manager/server.py). Every change goes: plan -> confirm -> apply. */
'use strict';

const TOKEN = (location.hash.match(/t=([^&]+)/) || [])[1] || sessionStorage.getItem('t') || '';
if (TOKEN) sessionStorage.setItem('t', TOKEN);
history.replaceState(null, '', location.pathname);

const $ = (sel, el = document) => el.querySelector(sel);
const main = $('#main');
const sheetEl = $('#sheet');
const sheetBody = $('#sheet-body');
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const int = (n) => (n === null || n === undefined ? '–' : new Intl.NumberFormat('en-US').format(n));
const plural = (n, word) => `${int(n)} ${word}${n === 1 ? '' : 's'}`;
const NOT_REPORTED = 'not reported in the information source';

class Disconnected extends Error {}
async function api(path, body) {
	let res;
	try {
		res = await fetch(path, {
			method: body ? 'POST' : 'GET',
			headers: { 'X-Token': TOKEN, ...(body ? { 'Content-Type': 'application/json' } : {}) },
			body: body ? JSON.stringify(body) : undefined
		});
	} catch {
		// the request never reached the back end: it has stopped or is restarting
		throw new Disconnected('The manager\u2019s back end is not responding.');
	}
	const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
	if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
	return data;
}

let S = null; // state of the three places
let view = { name: 'overview' };
let archive = null;
let db = null;

/* ------------------------------------------------------------------ keeping the place while a view is redrawn */
/** Where the reader is: scroll positions (elements with data-keep), and the focused element with its
    text selection. `restorePlace` puts it back after the view was drawn again. */
function markPlace() {
	const at = document.activeElement;
	const inside = at && at !== main && main.contains(at);
	const data = inside ? [...at.attributes].filter((x) => x.name.startsWith('data-') && x.name !== 'data-keep').map((x) => `[${x.name}="${CSS.escape(x.value)}"]`).join('') : '';
	let sel = null;
	try { if (inside && at.selectionStart !== null && at.selectionStart !== undefined) sel = [at.selectionStart, at.selectionEnd]; } catch { /* a field without a text selection */ }
	return {
		y: scrollY, sel, focus: !inside ? '' : at.id ? `#${CSS.escape(at.id)}` : data,
		scrolls: [...main.querySelectorAll('[data-keep]')].map((el) => [el.dataset.keep, el.scrollTop, el.scrollLeft, el.scrollTop > 0 && el.scrollTop + el.clientHeight >= el.scrollHeight - 30])
	};
}
function restorePlace(p) {
	for (const [k, top, left, end] of p.scrolls) {
		const el = main.querySelector(`[data-keep="${CSS.escape(k)}"]`);
		if (el) { el.scrollTop = end && el.classList.contains('live') ? el.scrollHeight : top; el.scrollLeft = left; }
	}
	const el = p.focus && main.querySelector(p.focus);
	if (el) {
		el.focus({ preventScroll: true });
		if (p.sel) try { el.setSelectionRange(...p.sel); } catch { /* not a text field any more */ }
	}
	scrollTo(0, p.y);
}

/* ------------------------------------------------------------------ sheets (modal dialogs) */
let sheetSeq = 0;                 // grows whenever another sheet is shown or the sheet is closed: an answer for an older number comes too late
/** Show a sheet; returns its number, or 0 when a running operation holds the window (`own` is that operation). */
function openSheet(html, wide = false, own = false) {
	if (sheetBody.dataset.locked === '1' && !own) return 0;
	sheetEl.classList.toggle('wide', wide);
	sheetBody.innerHTML = html;
	nameSheet();
	if (!sheetEl.open) sheetEl.showModal();
	const first = sheetBody.querySelector('[autofocus]') || sheetBody.querySelector('input, select, textarea, button');
	first?.focus();
	return ++sheetSeq;
}
const nameSheet = () => sheetEl.setAttribute('aria-label', $('h2', sheetBody)?.textContent.trim() || 'Dialog');
function closeSheet() {
	if (sheetEl.open) sheetEl.close();
}
/** Put the open sheet aside, with everything that was filled in; the function that is returned brings it back. */
function coverSheet() {
	const box = document.createDocumentFragment();
	const wide = sheetEl.classList.contains('wide');
	const at = document.activeElement;
	const scrolls = [...sheetBody.querySelectorAll('.srows, #fields')].map((el) => [el, el.scrollTop]);
	const top = sheetEl.scrollTop;
	box.append(...sheetBody.childNodes);
	return () => {
		sheetBody.replaceChildren(box);
		sheetEl.classList.toggle('wide', wide);
		nameSheet();
		sheetSeq += 1;
		for (const [el, y] of scrolls) el.scrollTop = y;
		sheetEl.scrollTop = top;
		at?.focus?.({ preventScroll: true });
	};
}
/** A message inside the sheet that is open, above its buttons, so that nothing filled in is lost. */
function sheetError(title, message) {
	$('.sheet-error', sheetBody)?.remove();
	const el = document.createElement('div');
	el.className = 'note sheet-error';
	el.setAttribute('role', 'alert');
	el.innerHTML = `<strong>${esc(title)}</strong><br><span style="white-space:pre-wrap">${esc(message)}</span>`;
	const actions = [...sheetBody.querySelectorAll('.sheet-actions')].pop();
	actions ? actions.before(el) : sheetBody.append(el);
	el.scrollIntoView({ block: 'nearest' });
}
/** "Working on it", shown at once. Cancel goes back to the sheet that was open before, if any. */
function waitSheet(title, text, back = null, wide = false) {
	const my = openSheet(`<h2><span class="spin"></span>${esc(title)}</h2><p class="caption">${esc(text)}</p><div class="sheet-actions"><button class="btn" id="stop-wait">Cancel</button></div>`, wide);
	if (my) $('#stop-wait').onclick = () => (back ? back() : closeSheet());
	return my;
}
sheetEl.addEventListener('cancel', (e) => {
	if (sheetBody.dataset.locked === '1') e.preventDefault(); // a running operation cannot be dismissed
});
sheetEl.addEventListener('close', () => { sheetSeq += 1; });
function alertSheet(title, message) {
	openSheet(`<h2>${esc(title)}</h2><p style="white-space:pre-wrap">${esc(message)}</p><div class="sheet-actions"><button class="btn primary" data-close>OK</button></div>`);
}
sheetBody.addEventListener('click', (e) => {
	if (e.target.closest('[data-close]')) closeSheet();
});

/** A line at the bottom of the window for some seconds, with a way to take the step back. */
let toastTimer = null;
function toast(text, undo) {
	const el = $('#toast');
	clearTimeout(toastTimer);
	el.innerHTML = `<span>${esc(text)}</span>${undo ? '<button class="btn small" id="undo">Undo</button>' : ''}`;
	el.hidden = false;
	toastTimer = setTimeout(() => { el.hidden = true; }, undo ? 15000 : 6000);
	if (undo) $('#undo').onclick = async () => {
		el.hidden = true;
		try { await undo(); } catch (e) { alertSheet('This could not be undone', e.message); }
	};
}

const SESSION_OPS = ['research', 'research_many', 'research_stop', 'refetch', 'discovery', 'discovery_stop', 'discovery_delete'];
/** Describe the operation, wait for the user's decision, then carry it out and show progress.
    A sheet that is open (a form, a screening) is kept underneath: Back, or an error, returns to it.
    choose: the plan can still be given another model and effort. */
async function review(op, { danger = false, confirmLabel = 'Confirm', after, choose = false } = {}) {
	if (sheetBody.dataset.locked === '1') return false;
	const back = sheetEl.open ? coverSheet() : null;
	let my = waitSheet('Preparing the plan…', 'Nothing is changed before you confirm.', back);
	let plan;
	try {
		plan = await api('/api/plan', op);
	} catch (e) {
		if (my !== sheetSeq) return false;
		if (back) { back(); sheetError('This cannot be done', e.message); } else alertSheet('This cannot be done', e.message);
		return false;
	}
	if (my !== sheetSeq) return false;                     // cancelled, or something else was opened meanwhile
	const warn = () => plan.warnings.map((w) => `<div class="note">${esc(w)}</div>`).join('');
	my = openSheet(`
		<p class="caption" style="margin:0">Please review before anything is changed</p>
		<h2 id="plan-title">${esc(plan.title)}</h2>
		${choose && MODELS ? `<div class="two"><div class="field"><label for="p-model">Model</label><select id="p-model">${modelOptions(op.model || '')}</select></div>
			<div class="field"><label for="p-effort">Effort</label><select id="p-effort">${effortOptions(op.effort || '')}</select></div></div>` : ''}
		<pre class="plan" id="plan-lines">${esc(plan.lines.join('\n'))}</pre>
		<div id="plan-warnings" class="stack">${warn()}</div>
		<div><h3 style="margin-bottom:6px">Where this takes effect</h3><ul class="where">${plan.where.map((w) => `<li>${esc(w)}</li>`).join('')}</ul></div>
		<div class="sheet-actions">
			${back ? '<button class="btn" id="back-to-form">Back</button><span style="flex:1"></span>' : ''}
			<button class="btn" data-close autofocus>Cancel</button>
			<button class="btn ${danger ? 'danger solid' : 'primary'}" id="go">${esc(confirmLabel)}</button>
		</div>`);
	return new Promise((resolve) => {
		const onClose = () => resolve(false);
		sheetEl.addEventListener('close', onClose, { once: true });
		const leave = (value) => { sheetEl.removeEventListener('close', onClose); resolve(value); };
		if (back) $('#back-to-form').onclick = () => { leave(false); back(); };
		if ($('#p-model')) for (const el of [$('#p-model'), $('#p-effort')]) el.onchange = async () => {
			$('#go').disabled = true;
			const asked = { ...op, model: $('#p-model').value, effort: $('#p-effort').value };
			try {
				const next = await api('/api/plan', asked);
				if (my !== sheetSeq || $('#p-model').value !== asked.model || $('#p-effort').value !== asked.effort) return;      // changed again: that answer counts
				plan = next;
				$('#plan-lines').textContent = plan.lines.join('\n');
				$('#plan-warnings').innerHTML = warn();
				$('.sheet-error', sheetBody)?.remove();
				$('#go').disabled = false;
			} catch (e) {
				if (my === sheetSeq) sheetError('This cannot be done', e.message);
			}
		};
		$('#go').addEventListener('click', async () => {
			sheetEl.removeEventListener('close', onClose);
			const ok = await runJob(plan.token, plan.title, { session: SESSION_OPS.includes(op.op), back });
			if (ok && after) after();
			resolve(ok);
		});
	});
}

async function runJob(token, title, { session = false, back = null } = {}) {
	sheetBody.dataset.locked = '1';
	openSheet(`<h2><span class="spin"></span>${esc(title)}</h2><pre class="log" id="log" role="log">Starting…</pre><div class="sheet-actions"><button class="btn primary" id="done" disabled>Working…</button></div>`, false, true);
	let ok = false;
	try {
		const { job: id } = await api('/api/apply', { token });
		for (let silent = 0, wait = 250; ; wait = 900) {
			await new Promise((r) => setTimeout(r, wait));
			let job;
			try {
				job = await api(`/api/job?id=${encodeURIComponent(id)}`);
				silent = 0;
			} catch (e) {
				if (!(e instanceof Disconnected) || ++silent > 5) throw e;
				continue;
			}
			const el = $('#log');
			el.textContent = job.log.join('\n') || 'Working…';
			el.scrollTop = el.scrollHeight;
			if (job.status !== 'running') {
				ok = job.status === 'done';
				break;
			}
		}
	} catch (e) {
		$('#log').textContent += `\n\n${e.message}`;
	}
	if (!session) screenAll = null;                        // the screening result belongs to the data as it was
	await refresh(session ? 'sessions' : true);            // what this Mac holds is read again before the sheet can be closed
	sheetBody.dataset.locked = '';
	$('h2', sheetBody).innerHTML = esc(ok ? 'Done' : 'Not done');
	nameSheet();
	const btn = $('#done');
	btn.disabled = false;
	btn.textContent = 'Close';
	btn.addEventListener('click', closeSheet);
	if (!ok && back) {
		btn.insertAdjacentHTML('beforebegin', '<button class="btn" id="back-to-form">Back to what you filled in</button>');
		$('#back-to-form').onclick = back;
	}
	return ok;
}

/* ------------------------------------------------------------------ state */
const FAILED = {};                // what could not be read: {database, archive: message}
let CHECKING = false;             // GitHub and the website are being asked
let placesSeq = 0;
const FOLLOWS_ITSELF = ['table', 'research', 'discovery'];        // sections a background refresh does not redraw
/** Read what this Mac holds, show it, then ask GitHub and the website (they take a second or more).
    all: also the database (after a change); 'sessions': a session was started or stopped. */
async function refresh(all = false) {
	const [st, d, a] = await Promise.allSettled([api('/api/state?quick=1'), all === true || !db ? api('/api/database') : db, api('/api/archive')]);
	if (st.status === 'rejected') {
		const e = st.reason;
		const lost = e instanceof Disconnected;
		if (S && all !== true && !main.querySelector('#retry')) return;       // one unanswered background question: the next one shows whether it matters
		main.innerHTML = `<div class="empty"><strong>${lost ? 'The manager lost the connection to its back end.' : 'The manager cannot read the database.'}</strong><br>${
			lost ? 'It is restarted automatically; this view reloads in a moment. Your database is not affected.' : esc(e.message)
		}<br><br><button class="btn primary" id="retry">Try again</button></div>`;
		$('#retry').onclick = () => refresh(true);
		if (lost) setTimeout(() => document.querySelector('#retry') && refresh(true), 4000);
		return;
	}
	const lostBefore = !!main.querySelector('#retry');
	S = st.value;
	if (d.status === 'fulfilled') { db = d.value; FAILED.database = ''; } else { FAILED.database = d.reason.message; db ||= []; }
	if (a.status === 'fulfilled') { archive = a.value; FAILED.archive = ''; } else { FAILED.archive = a.reason.message; archive ||= []; }
	paintFrame();
	if (all === true || lostBefore || !FOLLOWS_ITSELF.includes(view.name)) render(all !== true);
	if (all !== 'sessions') checkPlaces(all === true);
}
async function checkPlaces(fresh) {
	const my = ++placesSeq;
	CHECKING = true;
	let got = null;
	try { got = await api(`/api/state${fresh ? '?fresh=1' : ''}`); } catch { /* shown as not checked; the next look asks again */ }
	if (my !== placesSeq) return;
	CHECKING = false;
	if (got) S = got; else S.checking = false;
	paintFrame();
	if (['overview', 'changes', 'analyte', 'database'].includes(view.name) && !main.querySelector('#retry')) render(true);
}
/** The parts around the view: the numbers in the side bar, Publish, the state of the connection. */
function paintFrame() {
	const pending = (archive || []).filter((r) => r.status === 'new' || r.status === 'update').length;
	$('#n-archive').textContent = pending || '';
	if (S.sessions) {                                 // a running session shows on its section wherever you are
		$('#n-research').textContent = S.sessions.research || '';
		$('#n-discovery').textContent = S.sessions.discovery ? '1' : '';
		const n = S.sessions.needs_you || 0;
		$('#n-needs').textContent = n ? '!' : '';
		$('#n-needs').title = n ? `${plural(n, 'session')} ${n === 1 ? 'needs' : 'need'} you` : '';
	}
	$('#n-changes').textContent = S.unpublished.commits.length || '';
	$('#publish').hidden = !S.unpublished.commits.length;
	$('#conn').textContent = S.checking ? 'Asking GitHub and the website…' : S.online ? 'Connected to GitHub' : 'GitHub not reachable; showing the last known state';
	const old = $('#outdated');
	old.hidden = !S.outdated;
	if (S.outdated && !old.innerHTML) {
		old.innerHTML = `<strong>The manager was updated.</strong> <span>${S.can_restart ? 'Restart it to use the new version.' : 'Quit it and open it again to use the new version.'} Research sessions go on.</span>${S.can_restart ? ' <button class="btn small" id="restart">Restart</button>' : ''}`;
		if ($('#restart')) $('#restart').onclick = async () => {
			try { await api('/api/restart', {}); $('#restart').textContent = 'Restarting…'; $('#restart').disabled = true; } catch (e) { alertSheet('The manager could not restart', e.message); }
		};
	}
	if (!S.outdated) old.innerHTML = '';
}
/** A button that starts a refresh says so until it is done. */
async function whileBusy(btn, word, work) {
	const label = btn.textContent;
	btn.disabled = true;
	btn.innerHTML = `<span class="spin"></span>${esc(word)}`;
	try { await work(); } finally { if (btn.isConnected) { btn.disabled = false; btn.textContent = label; } }
}

let researchTimer = null;
let discoveryTimer = null;
function go(next) {
	clearTimeout(researchTimer);
	clearTimeout(discoveryTimer);
	view = next;
	if (next.name !== 'table') draft = newDraft();        // unsaved changes of a table are kept by the back end (see storeDraft)
	for (const b of document.querySelectorAll('#nav button')) {
		const on = b.dataset.view === (view.root || view.name);
		b.classList.toggle('on', on);
		on ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current');
	}
	render();
	main.focus();
	scrollTo(0, 0);
}
$('#nav').addEventListener('click', (e) => {
	const b = e.target.closest('button[data-view]');
	if (b) go({ name: b.dataset.view });
});
$('#publish').addEventListener('click', publish);
// a row of a list that opens something works with the keyboard as well
main.addEventListener('keydown', (e) => {
	if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('.item.click')) {
		e.preventDefault();
		e.target.click();
	}
});

function publish() {
	return review({ op: 'publish' }, { confirmLabel: 'Publish' });
}

/* ------------------------------------------------------------------ views */
/** auto: nobody asked for it (a refresh in the background), so the place in the view is kept. */
function render(auto = false) {
	if (!S) return;
	if (auto && view.name === 'settings') return;          // a form: what is being typed is not drawn over
	const place = auto ? markPlace() : null;
	({ overview, archive: archiveView, database: databaseView, analyte: analyteView, table: tableView, changes: changesView, settings: settingsView, screening: screeningView, report: reportView, research: researchView, discovery: discoveryView })[view.name]();
	if (place) restorePlace(place);
}

function placeCard(where, d, extra) {
	return `<div class="card"><div class="where">${where}</div><div class="big">${int(d.rows)}</div>
		<p class="muted">evidence rows · ${int(d.analytes)} analytes${d.tables !== undefined ? ` · ${int(d.tables)} tables` : ''}</p>
		<p class="caption" style="margin-top:10px">${extra}</p></div>`;
}
/** Hide the rows of a list that do not hold every word that was typed. */
function sift(input, items, none, more = () => true) {
	const words = plainName(input.value).split(' ').filter(Boolean);
	let n = 0;
	for (const el of items) {
		el.hidden = !(words.every((w) => el.dataset.words.includes(w)) && more(el));
		n += el.hidden ? 0 : 1;
	}
	if (none) none.hidden = n > 0;
	return n;
}

function overview() {
	const u = S.unpublished.commits.length;
	const w = S.website;
	const run = w.last_run;
	const building = run && run.status !== 'completed';
	const failed = run && run.status === 'completed' && run.conclusion !== 'success';
	const siteBehind = w.reachable && w.rows !== S.github.rows;
	const pending = archive.filter((r) => r.status === 'new' || r.status === 'update');
	const b = S.website_build && S.website_build.state !== 'done' ? S.website_build : null;       // the build of the last publish, followed from here
	const needs = S.sessions?.needs_you || 0;
	main.innerHTML = `
		<div class="head"><div><h1>Overview</h1><p class="muted">Where the database stands, in its three places.</p></div>
			<button class="btn" id="reload" ${CHECKING ? 'disabled' : ''}>${CHECKING ? '<span class="spin"></span>Refreshing…' : 'Refresh'}</button></div>
		${needs ? `<div class="note" id="needs-you" style="margin-bottom:20px">${plural(needs, 'research session')} ${needs === 1 ? 'needs' : 'need'} you. <button class="btn small" data-go="research" style="margin-left:8px">Open Research</button></div>` : ''}
		${(S.drafts || []).map((d) => `<div class="note info" style="margin-bottom:20px">${plural(d.n, 'change')} in <span class="mono">${esc(d.file)}</span> ${d.n === 1 ? 'is' : 'are'} not saved yet. <button class="btn small" data-draft="${esc(d.analyte)}|${esc(d.file)}" style="margin-left:8px">Open the table</button></div>`).join('')}
		<div class="places">
			${placeCard('This Mac', S.local, S.local.head ? `Last change: ${esc(S.local.head.subject)}` : '')}
			${placeCard('GitHub', S.github, S.repo_url ? `<a href="${esc(S.repo_url)}" target="_blank">${esc(S.repo_url.replace('https://', ''))}</a>` : 'no GitHub remote')}
			${w.reachable ? placeCard('Website', w, `<a href="${esc(w.url)}" target="_blank">${esc(w.url.replace('https://', ''))}</a>`) : `<div class="card"><div class="where">Website</div><div class="big">–</div><p class="muted">${w.reachable === null || CHECKING ? 'asking…' : 'not reachable'}</p></div>`}
		</div>
		<div class="link-row">
			<div class="sync ${u ? 'attn' : S.behind ? 'warn' : ''}">
				<span><span class="dot ${u ? 'attn' : S.behind ? 'warn' : ''}"></span>${
					u ? `${plural(u, 'change')} on this Mac ${u === 1 ? 'is' : 'are'} not on GitHub yet` : S.behind ? `GitHub has ${plural(S.behind, 'change')} that ${S.behind === 1 ? 'is' : 'are'} not on this Mac` : 'This Mac and GitHub hold the same data'
				}</span>
				${u ? '<button class="btn primary" id="pub">Publish…</button>' : S.behind ? '<button class="btn" id="pull">Update this Mac…</button>' : ''}
			</div>
			<div class="sync ${b ? (b.state === 'failed' ? 'warn' : 'attn') : failed ? 'warn' : building || siteBehind ? 'attn' : ''}" id="site-sync">
				<span><span class="dot ${b ? (b.state === 'failed' ? 'warn' : 'attn') : failed ? 'warn' : building || siteBehind ? 'attn' : w.reachable ? '' : 'off'}"></span>${
					b ? esc(b.text) : w.reachable === null ? 'Asking the website…' : failed ? 'The last website build failed; the website shows the previous version' : building ? 'The website is being rebuilt from GitHub…' : !w.reachable ? 'The website could not be reached' : siteBehind ? 'The website does not show the latest GitHub data yet' : 'The website shows what is on GitHub'
				}</span>
				${b?.url || run ? `<a class="btn" href="${esc(b?.url || run.url)}" target="_blank">Details</a>` : ''}
			</div>
		</div>
		${S.interrupted ? `<div class="note" id="interrupted" style="margin-bottom:20px">The last operation was interrupted before it finished: ${esc(S.interrupted.title)}. It left ${plural(S.interrupted.files.length, 'changed file')} behind (for example ${esc(S.interrupted.files[0])}), and nothing else can be changed until they are put back. <button class="btn small" id="recover" style="margin-left:8px">Restore…</button></div>` : ''}
		${S.busy_elsewhere ? `<div class="note" id="busy-elsewhere" style="margin-bottom:20px">Another copy of the manager is still finishing an operation on this repository (for example one that was running when the app was closed). It ends by itself; nothing can be changed here until then. Use Refresh in a moment.</div>` : ''}
		${S.uncommitted.length && !S.interrupted && !S.busy_elsewhere ? `<div class="note" style="margin-bottom:20px">There are ${S.uncommitted.length} changed files in the repository that this app did not make (for example ${esc(S.uncommitted[0])}). Commit or discard them before making changes here.</div>` : ''}
		<div class="section"><h2>New in the archive</h2>
			${FAILED.archive ? `<div class="note">The archive could not be read: ${esc(FAILED.archive)}</div>` : pending.length ? `<div class="list">${pending.slice(0, 6).map(runItem).join('')}</div>${pending.length > 6 ? `<p class="caption" style="margin-top:8px">and ${pending.length - 6} more in “New from archive”.</p>` : ''}` : `<div class="empty">Every run of the archive that can be imported is already in the database.</div>`}
		</div>
		<div class="section"><h2>Not published yet</h2>
			${u ? `<div class="list">${S.unpublished.commits.map((c) => `<div class="item"><div class="grow"><div class="t">${esc(c.subject)}</div><div class="s mono">${esc(c.sha)} · ${esc((c.date || '').replace('T', ' ').slice(0, 16))}</div></div><span class="chip new">only on this Mac</span></div>`).join('')}</div>` : `<div class="empty">Nothing is waiting to be published.</div>`}
		</div>`;
	$('#reload').onclick = () => { CHECKING = true; render(true); refresh(true); };
	for (const el of main.querySelectorAll('[data-go]')) el.onclick = () => go({ name: el.dataset.go });
	for (const el of main.querySelectorAll('[data-draft]')) el.onclick = () => openTable(...el.dataset.draft.split('|'));
	if ($('#pub')) $('#pub').onclick = publish;
	if ($('#pull')) $('#pull').onclick = () => review({ op: 'pull' }, { confirmLabel: 'Update this Mac' });
	if ($('#recover')) $('#recover').onclick = () => review({ op: 'recover' }, { danger: true, confirmLabel: 'Restore' });
	bindRuns();
}

const RUN_CHIP = { new: ['new', 'Not in the database'], update: ['new', 'Differs from the database'], imported: ['ok', 'In the database'], rejected: ['', 'All rows rejected'], invalid: ['warn', 'Cannot be imported'], unreadable: ['warn', 'Cannot be read'], no_table: ['', 'No extraction table'], no_evidence: ['', 'Searched, no evidence found'] };
/** The line of the checks that says whether Claude Code is signed in, with the way to sign in. */
function signinCheck(rd) {
	if (rd.signed_in === true) return '<li><span class="dot"></span>Claude Code is signed in</li>';
	if (rd.signed_in !== false) return '<li><span class="dot"></span>Claude Code sign-in could not be checked</li>';
	const doing = rd.signin?.running;
	return `<li><span class="dot warn"></span><span>Claude Code is not signed in.
		${doing ? `A sign-in page is open in your browser: finish there, and this updates by itself.${rd.signin.url ? ` If no page opened, open this address in your browser: <span class="mono" style="user-select:all;word-break:break-all">${esc(rd.signin.url)}</span>` : ''}`
		: '<button class="btn primary" data-signin style="margin-left:8px">Sign in…</button> <span class="caption">opens the Claude sign-in page in your browser</span>'}</span></li>`;
}
document.addEventListener('click', async (e) => {
	const b = e.target.closest && e.target.closest('[data-signin]');
	if (!b) return;
	b.disabled = true;
	try {
		await api('/api/signin', {});
	} catch (err) {
		b.insertAdjacentHTML('afterend', ` <span class="caption">${esc(err.message)}</span>`);
		return;
	}
	if (view.name === 'discovery') discoveryView(); else researchView();
});

function runItem(r) {
	const [cls, label] = RUN_CHIP[r.status] || ['', r.status];
	const can = r.status === 'new' || r.status === 'update';
	return `<div class="item" data-status="${esc(r.status)}" data-words="${esc(plainName(`${r.analyte || ''} ${r.interferent || ''} ${r.topic} ${r.run} ${r.run_id || ''}`))}"><div class="grow">
			<div class="t">${esc(r.analyte || r.topic.split('__')[0])} · ${esc(r.interferent || r.topic.split('__')[1] || '')}</div>
			<div class="s">${r.rows !== undefined ? `${plural(r.rows, 'row')}${r.status === 'update' ? ` (database has ${int(r.local_rows)})` : ''} · ` : ''}${r.aps !== null && r.aps !== undefined ? `APS ${esc(r.aps)} % · ` : ''}${esc(r.run)}${r.versions > 1 ? ` · ${r.versions} versions, latest used` : ''}${r.left_out && r.status !== 'rejected' ? ` · ${plural(r.left_out, 'row')} left out by the criteria` : ''}${r.note ? ` · ${esc(r.note)}` : ''}</div>
		</div>${r.unfinished && can ? '<span class="chip warn" title="The run\'s own record says its extraction is not finished. Continue it under Research before importing.">research unfinished</span>' : ''}<span class="chip ${cls}">${label}</span>
		${can && (r.status === 'update' || r.cause_in_database) ? `<button class="btn" data-import="${esc(r.path)}" title="${r.status === 'update' ? 'Put this table in place of the one in the database' : 'Choose analyte and cause yourself'}">${r.status === 'update' ? 'Replace table…' : 'Import…'}</button><button class="btn primary" data-addnew="${esc(r.path)}" title="Adds only articles the database does not have yet; nothing in it is changed">Add new rows…</button>`
			: can ? `<button class="btn primary" data-import="${esc(r.path)}">Import…</button>` : ''}</div>`;
}
function bindRuns() {
	for (const b of main.querySelectorAll('[data-import]')) b.onclick = () => importSheet(b.dataset.import);
	for (const b of main.querySelectorAll('[data-addnew]')) b.onclick = () => importSheet(b.dataset.addnew, true);
}

const ARCHIVE_SHOW = [['', 'All runs'], ['waiting', 'Waiting to be imported'], ['imported', 'In the database'], ['no_evidence', 'No evidence found'], ['no_table', 'No extraction table'], ['bad', 'Cannot be imported or read'], ['rejected', 'All rows rejected']];
const ARCHIVE_SORT = { status: ['Waiting first', null], newest: ['Newest first', (x, y) => String(y.created || '').localeCompare(String(x.created || ''))], name: ['By name', (x, y) => `${x.analyte || x.topic} ${x.interferent || ''}`.localeCompare(`${y.analyte || y.topic} ${y.interferent || ''}`)] };
function archiveView() {
	const fresh = archive.filter((r) => r.status === 'new' && !r.unfinished && !r.cause_in_database).length;
	const by = ARCHIVE_SORT[view.sort]?.[1];
	const runs = by ? [...archive].sort(by) : archive;
	main.innerHTML = `<div class="head"><div><h1>New from archive</h1><p class="muted">${esc(S.archive)}</p></div><div class="row-actions">${fresh > 1 ? '<button class="btn" id="several">Import several…</button>' : ''}<button class="btn" id="reload">Rescan</button></div></div>
		${FAILED.archive ? `<div class="note" style="margin-bottom:14px">The archive could not be read: ${esc(FAILED.archive)}</div>` : ''}
		${!S.archive_exists ? `<div class="empty">The archive folder was not found. Set it in Settings.</div>` : archive.length ? `<div class="tools"><input id="a-find" type="search" aria-label="Find a run" placeholder="Find an analyte, interferent or run" value="${esc(view.find || '')}">
			<select id="a-show" aria-label="Which runs">${ARCHIVE_SHOW.map(([v, l]) => `<option value="${v}" ${v === (view.show || '') ? 'selected' : ''}>${l}</option>`).join('')}</select>
			<select id="a-sort" aria-label="Order">${Object.entries(ARCHIVE_SORT).map(([v, [l]]) => `<option value="${v}" ${v === (view.sort || 'status') ? 'selected' : ''}>${l}</option>`).join('')}</select><span class="caption" id="a-count"></span></div>
			<div class="list">${runs.map(runItem).join('')}</div><p class="caption" id="a-none" hidden>No run matches.</p>` : `<div class="empty">No runs found in the archive folder.</div>`}`;
	$('#reload').onclick = () => whileBusy($('#reload'), 'Rescanning…', () => refresh(true));
	if ($('#several')) $('#several').onclick = importManySheet;
	if ($('#a-find')) {
		const group = (st) => ({ new: 'waiting', update: 'waiting', invalid: 'bad', unreadable: 'bad' })[st] || st;
		const look = () => {
			view.find = $('#a-find').value;
			view.show = $('#a-show').value;
			const n = sift($('#a-find'), main.querySelectorAll('.item'), $('#a-none'), (el) => !view.show || group(el.dataset.status) === view.show);
			$('#a-count').textContent = n === archive.length ? plural(n, 'run') : `${int(n)} of ${plural(archive.length, 'run')}`;
		};
		$('#a-find').oninput = look;
		$('#a-show').onchange = look;
		$('#a-sort').onchange = () => { view.sort = $('#a-sort').value; render(true); };
		look();
	}
	bindRuns();
}

const STATUS_CHIP = { new: ['new', 'only on this Mac'], changed: ['new', 'changed on this Mac'], published: ['ok', 'published'] };
function databaseView() {
	const row = (a, t) => {
		const [cls, label] = STATUS_CHIP[t.status] || ['', t.status];
		return `<div class="item click" role="button" tabindex="0" hidden data-table="${esc(a.folder)}|${esc(t.file)}" data-words="${esc(plainName(`${a.component} ${a.synonyms || ''} ${a.folder} ${t.interferent} ${t.file}`))}"><div class="grow"><div class="t">${esc(a.component)} · ${esc(t.interferent)}</div><div class="s mono">${esc(t.file)}</div></div><span class="chip ${cls}">${label}</span><span class="num muted">${plural(t.rows, 'row')}</span></div>`;
	};
	main.innerHTML = `<div class="head"><div><h1>Database</h1><p class="muted">${int(S.local.rows)} evidence rows in ${int(S.local.tables)} tables on this Mac.</p></div></div>
		${FAILED.database ? `<div class="note" style="margin-bottom:14px">The database could not be read: ${esc(FAILED.database)}</div>` : ''}
		<div class="tools"><input id="db-find" type="search" aria-label="Find a table" placeholder="Find an analyte, interferent or table" value="${esc(view.find || '')}">
			<select id="db-sort" aria-label="Order">${[['', 'Usual order'], ['name', 'By name'], ['rows', 'Most rows first']].map(([v, l]) => `<option value="${v}" ${v === (view.sort || '') ? 'selected' : ''}>${l}</option>`).join('')}</select>
			<form id="goto"><input id="row-id" class="mono" aria-label="Row id" placeholder="Row id, to open that row"><button class="btn">Go to row</button></form></div>
		<div class="list" id="analytes">${[...db].sort(view.sort === 'name' ? (x, y) => x.component.localeCompare(y.component) : view.sort === 'rows' ? (x, y) => y.rows - x.rows : () => 0).map((a) => {
			const pend = a.tables.filter((t) => t.status !== 'published').length;
			return `<div class="item click" role="button" tabindex="0" data-analyte="${esc(a.folder)}"><div class="grow"><div class="t">${esc(a.component)}</div><div class="s">${esc(a.system)} · ${esc(a.unit)} · APS ${esc(a.aps_text)}</div></div>
				${pend ? `<span class="chip new">${plural(pend, 'table')} not published</span>` : ''}<span class="num muted">${plural(a.tables.length, 'table')} · ${plural(a.rows, 'row')}</span></div>`;
		}).join('')}</div>
		<div class="list" id="found" hidden>${db.flatMap((a) => a.tables.map((t) => row(a, t))).join('')}</div><p class="caption" id="db-none" hidden>No table matches.</p>`;
	for (const el of main.querySelectorAll('[data-analyte]')) el.onclick = () => go({ name: 'analyte', root: 'database', analyte: el.dataset.analyte });
	for (const el of main.querySelectorAll('[data-table]')) el.onclick = () => openTable(...el.dataset.table.split('|'));
	const look = () => {
		view.find = $('#db-find').value;
		const on = !!plainName(view.find);
		$('#analytes').hidden = on;
		const n = sift($('#db-find'), main.querySelectorAll('[data-table]'), null);
		$('#found').hidden = !on || !n;
		$('#db-none').hidden = !on || n > 0;
	};
	$('#db-find').oninput = look;
	$('#db-sort').onchange = () => { view.sort = $('#db-sort').value; render(true); };
	$('#goto').onsubmit = async (e) => {
		e.preventDefault();
		try {
			const r = await api(`/api/find_row?id=${encodeURIComponent($('#row-id').value.trim())}`);
			openTable(r.analyte, r.file, r.row);
		} catch (err) {
			alertSheet('This row was not found', err.message);
		}
	};
	look();
}

function analyteView() {
	const a = db.find((x) => x.folder === view.analyte);
	if (!a) return go({ name: 'database' });
	main.innerHTML = `<div class="crumbs"><button id="back">Database</button> ›</div>
		<div class="head"><div><h1>${esc(a.component)}</h1><p class="muted">${esc(a.system)} · ${esc(a.unit)} · APS ${esc(a.aps_text)} · <span class="mono">${esc(a.folder)}</span></p></div>
			<div class="row-actions"><button class="btn" id="edit-an">Edit analyte…</button><button class="btn danger" id="del-an">Delete analyte…</button></div></div>
		<h2 style="margin-bottom:12px">Evidence tables</h2>
		<div class="list">${a.tables.map((t) => {
			const [cls, label] = STATUS_CHIP[t.status] || ['', t.status];
			return `<div class="item click" role="button" tabindex="0" data-file="${esc(t.file)}"><div class="grow"><div class="t">${esc(t.interferent)}${t.multi ? ' <span class="muted" style="font-weight:400">and related causes</span>' : ''}</div><div class="s mono">${esc(t.file)}</div></div>
				<span class="chip ${cls}">${label}</span><span class="num muted">${plural(t.rows, 'row')}${t.github_rows !== null && t.github_rows !== undefined && t.github_rows !== t.rows ? ` (GitHub ${int(t.github_rows)})` : ''}</span></div>`;
		}).join('')}</div>
		<div class="section"><h2>Interference causes</h2><div class="list">${a.causes.map((c) => `<div class="item"><div class="grow"><div class="t">${esc(c.name)}</div><div class="s"><span class="mono">${esc(a.id)}.${esc(c.key)}</span> · concept ${esc(c.concept)}${c.tables ? '' : ' · no table of its own'}</div></div><button class="btn" data-cause="${esc(c.key)}">Rename…</button></div>`).join('')}</div></div>`;
	$('#back').onclick = () => go({ name: 'database' });
	for (const el of main.querySelectorAll('[data-file]')) el.onclick = () => openTable(a.folder, el.dataset.file);
	for (const el of main.querySelectorAll('[data-cause]')) el.onclick = () => renameCauseSheet(a, a.causes.find((c) => c.key === el.dataset.cause));
	$('#edit-an').onclick = () => editAnalyteSheet(a);
	$('#del-an').onclick = () => review({ op: 'delete_analyte', analyte: a.folder }, { danger: true, confirmLabel: 'Delete analyte', after: () => go({ name: 'database' }) });
}

/** Under a System field: what criterion 22 will accept and reject for the text being typed. */
function specimenHint(inputId, hintId) {
	const input = $(`#${inputId}`);
	const hint = $(`#${hintId}`);
	if (!input || !hint) return;
	let timer = null;
	const update = async () => {
		try {
			hint.textContent = (await api(`/api/specimen?system=${encodeURIComponent(input.value)}`)).text;
		} catch {
			hint.textContent = '';
		}
	};
	input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(update, 200); });
	update();
}

function editAnalyteSheet(a) {
	const f = (id, label, value, hint = '') => `<div class="field"><label for="${id}">${label}</label><input id="${id}" value="${esc(value)}">${hint ? `<span class="caption">${hint}</span>` : ''}</div>`;
	openSheet(`<h2>Edit analyte</h2><p class="caption mono" style="margin:0">${esc(a.folder)} · id prefix ${esc(a.id)} (these cannot be changed: every row id depends on them)</p>
		<div class="two">${f('e-component', 'Component (name)', a.component)}${f('e-system', 'System / specimen', a.system)}
		${f('e-kind', 'Kind of property', a.kind_of_property)}${f('e-unit', 'Unit', a.unit)}
		${f('e-aps', 'APS, percent (allowable bias, relative)', a.aps)}${f('e-syn', 'Synonyms, separated by ;', a.synonyms)}</div>
		<div class="field"><label>Default APS of this analyte</label>
			<div class="seg" role="radiogroup" aria-label="Default APS">
				<label><input type="radio" name="e-kind-aps" value="percent" ${a.aps_kind === 'absolute' ? '' : 'checked'}><span><strong>Percent</strong><small>Rows are judged by their percent change against the percentage above.</small></span></label>
				<label><input type="radio" name="e-kind-aps" value="absolute" ${a.aps_kind === 'absolute' ? 'checked' : ''}><span><strong>Absolute</strong><small>Rows are judged by their absolute change, in one unit, against the value below.</small></span></label>
			</div></div>
		<div class="two" id="e-abs" ${a.aps_kind === 'absolute' ? '' : 'hidden'}>
			${f('e-abs-value', 'Absolute APS (value)', a.aps_absolute ?? '', 'For example 0.03 for pH, 1 for COHb percentage points, 0.2 for INR.')}
			<div class="field"><label for="e-abs-unit">Unit</label><input id="e-abs-unit" value="${esc(a.abs_unit || 'none recognised')}" disabled>
				<span class="caption">The analyte's reporting unit (the first unit named in "Unit" above). Changes reported in another unit of the same kind are converted to it.</span></div>
		</div>
		${f('e-note', 'APS note', a.aps_note)}
		<p class="caption" id="e-system-hint" style="margin:0"></p>
		<div class="sheet-actions"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ok">Review…</button></div>`);
	specimenHint('e-system', 'e-system-hint');
	const apsKind = () => document.querySelector('input[name=e-kind-aps]:checked')?.value || 'percent';
	for (const el of document.querySelectorAll('input[name=e-kind-aps]')) el.onchange = () => { $('#e-abs').hidden = apsKind() !== 'absolute'; };
	$('#ok').onclick = () => review({ op: 'edit_analyte', analyte: a.folder, component: $('#e-component').value, system: $('#e-system').value, kind_of_property: $('#e-kind').value, unit: $('#e-unit').value, aps_percent: $('#e-aps').value, aps_kind: apsKind(), aps_absolute: $('#e-abs-value').value, synonyms: $('#e-syn').value, aps_note: $('#e-note').value }, { confirmLabel: 'Save on this Mac' });
}

function renameCauseSheet(a, c) {
	const concepts = [...new Set(db.flatMap((x) => x.causes.map((y) => y.concept)))].sort();
	openSheet(`<h2>Rename an interference cause</h2><p class="caption mono" style="margin:0">${esc(a.id)}.${esc(c.key)} · ${esc(a.component)}</p>
		<div class="field"><label for="c-name">Canonical name, in English</label><input id="c-name" value="${esc(c.name)}" autofocus></div>
		<div class="field"><label for="c-concept">Concept (links the cause across analytes)</label><input id="c-concept" list="c-list" value="${esc(c.concept)}"><datalist id="c-list">${concepts.map((x) => `<option value="${esc(x)}">`).join('')}</datalist></div>
		<p class="caption">The id stays the same. The wording used by each paper, kept in the rows, is not changed.</p>
		<div class="sheet-actions"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ok">Review…</button></div>`);
	$('#ok').onclick = () => review({ op: 'rename_cause', analyte: a.folder, key: c.key, name: $('#c-name').value, concept: $('#c-concept').value }, { confirmLabel: 'Save on this Mac' });
}

/* ------------------------------------------------------------------ inclusion screening */
/** Show what the rejection criteria say about a run or a table, let the user decide row by row,
    and hand the final list of rejected rows to `next`. Nothing is changed here. */
async function screenSheet(target, next, { intro = '' } = {}) {
	const isRun = target.kind === 'run' && !target.leave_out;
	const back = sheetEl.open ? coverSheet() : null;
	const my = waitSheet('Screening…', 'Checking every row against the rejection criteria.', back, true);
	let r;
	try {
		r = await api('/api/screen', target);
	} catch (e) {
		if (my !== sheetSeq) return;
		if (back) { back(); return sheetError('The screening could not run', e.message); }
		return alertSheet('The screening could not run', e.message);
	}
	if (my !== sheetSeq) return;
	// what the user decided, by row; it stays when the sheet is drawn again after the DOIs were checked
	const kept = new Set(), manualFor = new Map();
	const shown = { auto: 100, hints: 100 };
	const STEP = 200;
	const draw = () => {
		const sm = r.summary;
		const auto = r.rows.filter((x) => x.reject.length);
		const before = r.rows.filter((x) => !x.reject.length && x.earlier);
		const hints = r.rows.filter((x) => !x.reject.length && !x.earlier && x.check.length);
		// reasons a person can give: the criteria a person can judge, and any criterion the
		// screening pointed at without deciding (an animal study or a specimen it was not sure about)
		const pointed = new Set(hints.flatMap((x) => x.check.map((e) => e.code)));
		const manual = Object.entries(r.criteria).filter(([code, c]) => c.hand || pointed.has(code));
		const ctx = (x) => `${esc(x.preview.interferent)} · ${esc(x.preview.platform)} · ${x.preview.change === null ? 'no numeric change' : esc(x.preview.change) + ' %'} · ${esc(x.preview.citation)}`;
		const counts = Object.entries(sm.by_criterion).sort((a, b) => b[1] - a[1]);
		const box = (x, head, why) => `<label class="srow"><input type="checkbox" ${x.reject.length ? 'data-auto' : 'data-earlier'}="${x.row}" ${kept.has(x.row) ? '' : 'checked'}><div><div><strong>Row ${x.row}</strong> · ${head}</div>${why}<div class="ctx">${ctx(x)}</div></div></label>`;
		const rest = (list, kind, what) => (list.length > shown[kind] ? `<p class="caption">Showing the first ${int(shown[kind])} of ${int(list.length)}; ${what}. <button type="button" class="linklike" data-more="${kind}">Show more</button></p>` : '');
		// a run that is about true changes of the level altogether, or of which no row passes, is not imported
		const scoped = [...auto, ...hints].filter((x) => [...x.reject, ...x.check].some((e) => e.code === 'out_of_scope'));
		const none = sm.rejected >= sm.rows;
		const aside = isRun && (scoped.length || none);
		const offline = [r.dois_unreachable ? `${plural(r.dois_unreachable, 'DOI')} could not be checked` : '', r.retractions_unknown ? `for ${plural(r.retractions_unknown, 'article')} it is not known whether it was retracted` : ''].filter(Boolean).join('; ');
		openSheet(`<p class="caption" style="margin:0">Inclusion screening · nothing is changed yet</p><h2>${esc(r.label)}</h2>
			${intro ? `<p class="caption">${esc(intro)}</p>` : ''}
			<p><strong>${plural(sm.rows, 'row')}</strong>: ${int(sm.rows - sm.rejected)} pass, <strong>${int(sm.rejected)}</strong> rejected by an automatic criterion, ${int(sm.to_check)} to look at by hand. APS used: ${esc(r.aps ?? 'not set')} %.</p>
			${counts.length ? `<dl class="crit">${counts.map(([code, n]) => `<dt>Criterion ${r.criteria[code].no}</dt><dd>${esc(r.criteria[code].title)}</dd><dd class="num"><strong>${int(n)}</strong></dd>`).join('')}</dl>` : ''}
			${sm.by_criterion.verdict_inconsistent && r.aps_note ? `<div class="note">About criterion 17 for this analyte: ${esc(r.aps_note)} A verdict based on an absolute difference can therefore be right although the relative change says otherwise. Untick such rows to keep them.</div>` : ''}
			${auto.length ? `<h3>Rejected automatically <span class="muted" style="font-weight:400">(untick a row to keep it anyway)</span></h3>
			<div class="srows">${auto.slice(0, shown.auto).map((x) => box(x, x.reject.map((e) => `criterion ${e.no}`).join(', '), x.reject.map((e) => `<div class="why">${esc(e.detail)}</div>`).join(''))).join('')}</div>${rest(auto, 'auto', 'the others are rejected too')}` : '<p class="caption">No row is rejected by an automatic criterion.</p>'}
			${before.length ? `<h3>Rejected when this run was imported before <span class="muted" style="font-weight:400">(untick a row to take it this time)</span></h3>
			<div class="srows" id="earlier">${before.map((x) => box(x, `rejected ${esc(x.earlier.date || 'earlier')}`, `<div class="why">${esc(x.earlier.reason)}</div>`)).join('')}</div>` : ''}
			${hints.length ? `<h3>To look at by hand <span class="muted" style="font-weight:400">(kept unless you choose a reason)</span></h3>
			<div class="srows">${hints.slice(0, shown.hints).map((x) => `<div class="srow"><select data-manual="${x.row}" aria-label="Decision for row ${x.row}"><option value="">Keep</option>${manual.map(([code, c]) => `<option value="${code}" ${manualFor.get(x.row) === code ? 'selected' : ''}>Reject: ${esc(c.title)}</option>`).join('')}</select><div><div><strong>Row ${x.row}</strong></div>${x.check.map((e) => `<div class="why">${esc(e.detail)}</div>`).join('')}<div class="ctx">${ctx(x)}</div></div></div>`).join('')}</div>${rest(hints, 'hints', 'the others are kept')}` : ''}
			${aside ? `<div class="note" id="aside-note">${none ? 'No row of this run passes the screening.' : `${plural(scoped.length, 'row')} of this run ${scoped.length === 1 ? 'reports' : 'report'}, or may report, a true change of the level in the patient. That is out of scope: the measurement was right.`} “Import nothing” takes the run off the list of waiting runs, until it gets a newer table; its files stay in the archive.</div>` : ''}
			<label class="check"><input type="checkbox" id="dois" ${r.dois_checked ? 'checked disabled' : ''}> <span id="dois-text">Also ask doi.org whether each DOI exists and Crossref whether the article was retracted (sends only the DOIs)${r.dois_checked ? ` · ${offline || 'all could be checked'}` : ''}</span></label>
			<div class="sheet-actions">${back ? '<button class="btn" id="back-to-form">Back</button><span style="flex:1"></span>' : ''}<button class="btn" data-close>Cancel</button>${aside ? '<button class="btn" id="aside">Import nothing</button>' : ''}<button class="btn primary" id="ok">Continue…</button></div>`, true);
		if (aside) $('#aside').onclick = async () => {
			try {
				await api('/api/set_aside', { path: target.path, out_of_scope: scoped.length > 0 });
			} catch (e) {
				return sheetError('This could not be noted', e.message);
			}
			closeSheet();
			refresh();
			toast('Noted: nothing is imported from this run', async () => { await api('/api/untake', { path: target.path }); refresh(); });
		};
		const here = sheetSeq;
		if (back) $('#back-to-form').onclick = back;
		for (const el of sheetBody.querySelectorAll('[data-auto], [data-earlier]')) el.onchange = () => { const n = Number(el.dataset.auto || el.dataset.earlier); el.checked ? kept.delete(n) : kept.add(n); };
		for (const el of sheetBody.querySelectorAll('[data-manual]')) el.onchange = () => manualFor.set(Number(el.dataset.manual), el.value);
		for (const el of sheetBody.querySelectorAll('[data-more]')) el.onclick = () => {
			const top = sheetEl.scrollTop, lists = [...sheetBody.querySelectorAll('.srows')].map((x) => x.scrollTop);
			shown[el.dataset.more] += STEP;
			draw();
			sheetEl.scrollTop = top;
			[...sheetBody.querySelectorAll('.srows')].forEach((x, i) => { x.scrollTop = lists[i] || 0; });
		};
		if (!r.dois_checked) $('#dois').onchange = async () => {
			$('#dois').disabled = true;
			$('#dois-text').innerHTML = '<span class="spin"></span>Asking doi.org and Crossref… You can go on deciding meanwhile.';
			try {
				const next = await api('/api/screen', { ...target, check_dois: true });
				if (here !== sheetSeq) return;
				r = next;
				draw();
			} catch (e) {
				if (here !== sheetSeq) return;
				$('#dois').disabled = false;
				$('#dois').checked = false;
				$('#dois-text').textContent = `The DOIs could not be checked: ${e.message}`;
			}
		};
		$('#ok').onclick = () => {
			const rejects = auto.filter((x) => !kept.has(x.row)).map((x) => ({ row: x.row, criteria: x.reject.map((e) => `${e.no} ${e.code}`).join('; '), reason: x.reject.map((e) => e.detail).join(' | '), decided: 'automatic' }));
			for (const x of before) if (!kept.has(x.row)) rejects.push({ row: x.row, criteria: x.earlier.criteria, reason: x.earlier.reason, decided: x.earlier.decided || 'manual' });
			for (const x of hints) {
				const code = manualFor.get(x.row);
				if (code && r.criteria[code]) rejects.push({ row: x.row, criteria: `${r.criteria[code].no} ${code}`, reason: `${r.criteria[code].title}. ${x.check.map((e) => e.detail).join(' | ')}`, decided: 'manual' });
			}
			if (isRun && rejects.length >= sm.rows) return sheetError('No row is left', 'Every row of this run would be rejected, so there is nothing to import. Untick a row to keep it, or choose “Import nothing”.');
			next(rejects, sm);
		};
	};
	draw();
}

let screenAll = null;
let screenAllAsked = null;        // one request, however often the section is opened meanwhile
let CHECKS = null;                // the content report of the last build: how many findings of each kind
let RETRACTED = null;             // the check of every article against Crossref's retraction notices
let retractionTimer = null;
const whenOf = (t) => esc(String(t || '').replace('T', ' ').slice(0, 16));
async function screeningView() {
	clearTimeout(retractionTimer);
	const mine = view;
	if (!screenAll) {
		main.innerHTML = `<div class="head"><div><h1>Screening</h1><p class="muted">Checking every table against the rejection criteria…</p></div></div><div class="empty"><span class="spin"></span>This reads the whole database and takes a few seconds.</div>`;
		try {
			screenAllAsked ||= api('/api/screen_all').finally(() => { screenAllAsked = null; });
			const got = await screenAllAsked;
			screenAll = got;
			[CHECKS, RETRACTED] = await Promise.all([api('/api/content_report').catch((e) => ({ error: e.message, checks: [] })), api('/api/retractions')]);
		} catch (e) {
			if (view !== mine) return;
			main.innerHTML = `<div class="empty">${esc(e.message)}<br><br><button class="btn primary" id="again">Try again</button></div>`;
			$('#again').onclick = screeningView;
			return;
		}
		if (view !== mine) return;
	}
	const t = screenAll.tables;
	const total = t.reduce((n, x) => n + x.rejected, 0);
	const by = {};
	for (const x of t) for (const [k, n] of Object.entries(x.by_criterion)) by[k] = (by[k] || 0) + n;
	const place = markPlace();
	main.innerHTML = `<div class="head"><div><h1>Screening</h1><p class="muted">The database on this Mac against the rejection criteria. Nothing is rejected until you review a table and confirm.</p></div><div class="row-actions"><span class="caption" id="screened-at">Screened ${whenOf(screenAll.at)}</span><button class="btn" id="rescan">Screen again</button></div></div>
		<div class="card" style="margin-bottom:20px"><p><strong>${int(total)}</strong> rows in ${plural(t.filter((x) => x.rejected).length, 'table')} fail an automatic criterion.</p>
			<dl class="crit">${Object.entries(screenAll.criteria).sort((a, b) => a[1].no - b[1].no).map(([code, c]) => `<dt>Criterion ${c.no}</dt><dd>${esc(c.title)}${c.auto ? '' : ' <span class="muted">(decided by hand)</span>'}</dd><dd class="num">${c.auto ? `<strong>${int(by[code] || 0)}</strong>` : ''}</dd>`).join('')}</dl></div>
		${t.length ? `<div class="list">${t.map((x) => `<div class="item"><div class="grow"><div class="t">${esc(x.component)}</div><div class="s mono">${esc(x.file)}</div></div>
			${x.rejected ? `<span class="chip warn">${plural(x.rejected, 'row')} to reject</span>` : ''}${x.to_check ? `<span class="chip">${int(x.to_check)} to look at</span>` : ''}
			<button class="btn" data-screen="${esc(x.analyte)}|${esc(x.file)}">Review…</button></div>`).join('')}</div>` : `<div class="empty">Every row passes the automatic criteria.</div>`}
		<div class="section" id="retraction"><h2>Retracted articles</h2>${retractionBlock()}</div>
		<div class="section" id="content"><h2>Rows a person should look at</h2>
			<p class="caption">The build compares what the cells of a row say with each other and with other tables. A finding is a question to settle against the source, not an error by itself.${CHECKS?.at ? ` From the build of ${whenOf(CHECKS.at)}.` : ''}</p>
			${CHECKS?.error ? `<div class="empty">${esc(CHECKS.error)}</div>` : CHECKS?.checks.length ? `<div class="list">${CHECKS.checks.map((c) => `<div class="item click" role="button" tabindex="0" data-check="${esc(c.check)}"><div class="grow"><div class="t">${esc(c.title)}</div></div><span class="num muted">${plural(c.n, 'row')}</span></div>`).join('')}</div>` : '<div class="empty">The last build found nothing.</div>'}</div>`;
	restorePlace(place);
	$('#rescan').onclick = () => { screenAll = null; screeningView(); };
	for (const el of main.querySelectorAll('[data-screen]')) el.onclick = () => { const [analyte, file] = el.dataset.screen.split('|'); screenTable(analyte, file); };
	for (const el of main.querySelectorAll('[data-check]')) el.onclick = () => go({ name: 'report', root: 'screening', check: el.dataset.check });
	bindRetraction();
}

function retractionBlock() {
	const r = RETRACTED || {};
	const last = r.last;
	return `<div class="card">${r.running ? `<p><span class="spin"></span>Asking Crossref: ${int(r.done)} of ${int(r.total)} articles…</p>` : ''}
		${r.error ? `<div class="note">The check stopped: ${esc(r.error)}</div>` : ''}
		${last ? `<p>${last.found.length ? `<strong>${plural(last.found.length, 'article')}</strong> of the database ${last.found.length === 1 ? 'is' : 'are'} marked as retracted.` : 'No article of the database is marked as retracted.'} <span class="caption">Checked ${whenOf(last.at)}, ${plural(last.articles, 'DOI')}${last.unknown ? `; for ${int(last.unknown)} there was no answer or Crossref does not know them` : ''}.</span></p>
			${last.found.map((f) => `<div class="srow"><span class="chip warn">retracted</span><div><strong>${esc(f.citation)}</strong> · <a href="https://doi.org/${esc(encodeURI(f.doi))}" target="_blank">${esc(f.doi)}</a> · ${plural(f.rows, 'row')}<br>${f.tables.map((x) => `<button type="button" class="linklike" data-openrow="${esc(x.analyte)}|${esc(x.file)}|${x.row}">${esc(x.file)}, row ${x.row}</button>`).join('<br>')}</div></div>`).join('')}` : r.running ? '' : '<p class="caption">Asks Crossref about every article of the database (only the DOIs are sent, fifty at a time).</p>'}
		${r.running ? '' : `<button class="btn" id="check-retracted">${last ? 'Check again' : 'Check all articles'}</button>`}</div>`;
}
function bindRetraction() {
	for (const el of main.querySelectorAll('[data-openrow]')) el.onclick = () => { const [a, f, n] = el.dataset.openrow.split('|'); openTable(a, f, Number(n)); };
	const paint = () => { if ($('#retraction')) { $('#retraction').innerHTML = `<h2>Retracted articles</h2>${retractionBlock()}`; bindRetraction(); } };
	if ($('#check-retracted')) $('#check-retracted').onclick = async () => {
		try { RETRACTED = await api('/api/retractions', {}); } catch (e) { return alertSheet('The check could not start', e.message); }
		paint();
	};
	clearTimeout(retractionTimer);
	if (RETRACTED?.running) retractionTimer = setTimeout(async () => {
		try { RETRACTED = await api('/api/retractions'); } catch { /* asked again below */ }
		if (view.name === 'screening') paint();
	}, 1500);
}

/** The rows one check of the content report points at, each with a way to its place in the table. */
async function reportView() {
	const mine = view;
	if (!view.data) {
		main.innerHTML = '<div class="empty"><span class="spin"></span>Reading the report…</div>';
		try {
			view.data = await api(`/api/content_report?check=${encodeURIComponent(view.check)}`);
		} catch (e) {
			if (view === mine) main.innerHTML = `<div class="empty">${esc(e.message)}</div>`;
			return;
		}
		if (view !== mine) return;
	}
	const { rows, checks, at } = view.data;
	const words = plainName(view.find || '').split(' ').filter(Boolean);
	const hits = rows.filter((r) => { const t = plainName(`${r.row_id} ${r.detail}`); return words.every((w) => t.includes(w)); });
	const n = view.shown || 200;
	main.innerHTML = `<div class="crumbs"><button id="back">Screening</button> ›</div>
		<div class="head"><div><h1>${esc(checks.find((c) => c.check === view.check)?.title || view.check)}</h1><p class="muted">${plural(rows.length, 'row')} · build of ${whenOf(at)}</p></div></div>
		<div class="tools"><input id="rep-find" type="search" aria-label="Find a row" placeholder="Find in the rows and findings" value="${esc(view.find || '')}"><span class="caption">${hits.length === rows.length ? '' : `${int(hits.length)} of ${int(rows.length)}`}</span></div>
		<div class="list">${hits.slice(0, n).map((r) => `<div class="item click" role="button" tabindex="0" data-openrow="${esc(r.analyte)}|${esc(r.file)}|${r.row}"><div class="grow wrap"><div class="t">${esc(r.detail)}</div><div class="s mono">${esc(r.row_id)}</div></div><span class="muted">Open row ›</span></div>`).join('')}</div>
		${hits.length > n ? `<p style="margin-top:12px"><button class="btn" id="more">Show more (${int(hits.length - n)} left)</button></p>` : hits.length ? '' : '<p class="caption">No row matches.</p>'}`;
	$('#back').onclick = () => go({ name: 'screening' });
	const again = () => { const p = markPlace(); reportView(); restorePlace(p); };
	$('#rep-find').oninput = () => { view.find = $('#rep-find').value; again(); };
	if ($('#more')) $('#more').onclick = () => { view.shown = n + 400; again(); };
	const from = view;
	for (const el of main.querySelectorAll('[data-openrow]')) el.onclick = () => { const [a, f, i] = el.dataset.openrow.split('|'); openTable(a, f, Number(i), from); };
}

function screenTable(analyte, file, after) {
	screenSheet({ kind: 'table', analyte, file }, (rejects, sm) => {
		if (view.name === 'table' && rejects.length >= sm.rows) after = () => go({ name: 'analyte', root: 'database', analyte });      // the table is gone then
		if (!rejects.length) return alertSheet('Nothing to reject', 'No row is marked for rejection, so the table stays as it is.');
		review({ op: 'reject_rows', analyte, file, rejects }, { danger: true, confirmLabel: 'Reject and remove', after: () => { screenAll = null; if (after) after(); else if (view.name === 'screening') render(); } });
	});
}

/* ------------------------------------------------------------------ one evidence table */
let T = null; // the table on screen
let draft = newDraft();
function newDraft() {
	return { edits: new Map(), deletes: new Set(), adds: [] };
}
function draftSize() {
	return draft.edits.size + draft.deletes.size + draft.adds.length;
}
const PAGE = 100;
/** Unsaved changes are kept by the back end: leaving the table or quitting the app does not lose them. */
let storing = Promise.resolve();
function storeDraft() {
	if (!T) return storing;
	const body = { analyte: T.analyte, file: T.file, edits: [...draft.edits], deletes: [...draft.deletes], adds: draft.adds };
	storing = storing.then(() => api('/api/draft', body)).catch(() => { /* still on screen; stored with the next change */ });
	return storing;
}
window.__unsaved = () => (view.name === 'table' ? draftSize() : 0);
window.__flush = async () => { await storing; return draftSize(); };

const tableUrl = (analyte, file) => `/api/table?analyte=${encodeURIComponent(analyte)}&file=${encodeURIComponent(file)}`;
/** row: the number of a row to go to. from: the view "back" returns to. */
async function openTable(analyte, file, row = 0, from = null) {
	await storing;
	let got;
	try {
		got = await api(tableUrl(analyte, file));
	} catch (e) {
		return alertSheet('The table cannot be opened', e.message);
	}
	T = got;
	draft = newDraft();
	let note = '';
	if (T.draft && !T.draft.stale) {
		draft = { edits: new Map(T.draft.edits), deletes: new Set(T.draft.deletes), adds: T.draft.adds };
		note = `Your unsaved changes of ${String(T.draft.at || '').replace('T', ' ').slice(0, 16)} are here again.`;
	} else if (T.draft) {
		note = `The table was changed after your unsaved changes of ${String(T.draft.at || '').replace('T', ' ').slice(0, 16)}, so they no longer fit its rows and were dropped.`;
		storeDraft();
	}
	go({ name: 'table', root: 'database', analyte, file, page: 0, goto: row, note, from });
}
async function reloadTable() {
	const mine = view;
	draft = newDraft();
	await storeDraft();
	const got = await api(tableUrl(mine.analyte, mine.file));
	if (view !== mine) return;
	T = got;
	view.note = '';
	redrawTable();
}
function redrawTable() {
	const p = markPlace();
	tableView();
	restorePlace(p);
}
const valueOf = (i, c) => draft.edits.get(`${i}|${c}`) ?? T.rows[i - 1][c];
/** The rows to show, as their numbers in the table: found by the words typed, in the order chosen.
    Searching and sorting change what is shown, never the table. */
function tableOrder() {
	const words = String(view.find || '').toLowerCase().split(/\s+/).filter(Boolean);
	let idx = T.rows.map((_, k) => k + 1);
	if (words.length) idx = idx.filter((i) => { const t = `${T.row_ids[i - 1]} ${T.columns.map((_, c) => valueOf(i, c)).join(' ')}`.toLowerCase(); return words.every((w) => t.includes(w)); });
	if (view.sort) {
		const { c, dir } = view.sort;
		const num = (v) => { const m = String(v).replace(/−/g, '-').match(/^\s*[-+]?\d+(\.\d+)?/); return m ? Number(m[0]) : null; };
		const key = new Map(idx.map((i) => [i, [num(valueOf(i, c)), valueOf(i, c)]]));
		const empty = (v) => v === '' || v === NOT_REPORTED;
		idx.sort((x, y) => {
			const [a, s1] = key.get(x), [b, s2] = key.get(y);
			if (empty(s1) !== empty(s2)) return empty(s1) ? 1 : -1;                 // what is not reported stays at the end
			const d = a !== null && b !== null ? a - b : (a === null) - (b === null) || s1.localeCompare(s2);
			return d * dir || x - y;
		});
	}
	return idx;
}

function tableView() {
	const a = db.find((x) => x.folder === view.analyte);
	const meta = a?.tables.find((t) => t.file === view.file);
	const n = T.rows.length;
	const idx = tableOrder();
	const pages = Math.max(1, Math.ceil(idx.length / PAGE));
	if (view.goto) {                                       // a row was asked for: show its page and mark it
		const at = idx.indexOf(view.goto);
		if (at >= 0) view.page = Math.floor(at / PAGE);
		view.mark = view.goto;
	}
	view.page = Math.max(0, Math.min(view.page, pages - 1));
	const slice = idx.slice(view.page * PAGE, view.page * PAGE + PAGE);
	// one cell is reached with Tab, the others from there with the arrow keys
	if (!view.at || !slice.includes(view.at[0])) view.at = [view.mark && slice.includes(view.mark) ? view.mark : slice[0], 0];
	const cell = (i, c) => {
		const edited = draft.edits.has(`${i}|${c}`);
		const val = valueOf(i, c);
		return `<td class="cell ${edited ? 'edited' : ''} ${val === NOT_REPORTED ? 'nr' : ''}" data-row="${i}" data-col="${c}" tabindex="${view.at[0] === i && view.at[1] === c ? 0 : -1}" title="${esc(T.columns[c])}"><div>${esc(val)}</div></td>`;
	};
	const sorted = (c) => (view.sort?.c === c ? (view.sort.dir > 0 ? 'ascending' : 'descending') : 'none');
	const last = view.page === pages - 1;
	main.innerHTML = `<div class="crumbs">${view.from ? '<button id="b0">Back to the report</button> · ' : ''}<button id="b1">Database</button> › <button id="b2">${esc(a?.component || view.analyte)}</button> ›</div>
		<div class="head"><div><h1>${esc(meta?.interferent || view.file)}</h1><p class="muted mono">${esc(view.analyte)}/database/${esc(view.file)}</p></div>
			<div class="row-actions"><button class="btn" id="screen">Screen…</button><button class="btn" id="add">Add row…</button><button class="btn danger" id="deltable">Delete table…</button></div></div>
		${view.note ? `<div class="note info" id="draft-note" style="margin-bottom:12px">${esc(view.note)}</div>` : ''}
		<div class="tools"><input id="t-find" type="search" aria-label="Find rows" placeholder="Find rows" value="${esc(view.find || '')}"><span class="caption" id="t-count">${idx.length === n ? '' : `${int(idx.length)} of ${plural(n, 'row')}`}</span>
			<span class="caption" style="flex:1">Click a value (or press Enter on it) to change it, a column name to sort. Tick rows to delete them. Nothing is saved until you review and confirm.</span></div>
		<div class="grid-wrap" data-keep="grid"><table class="grid"><thead><tr><th class="pin">Row</th>${T.columns.map((c, k) => `<th title="${esc(T.definitions[c] || '')}" aria-sort="${sorted(k)}"><button class="th" data-sort="${k}">${esc(c)}${view.sort?.c === k ? (view.sort.dir > 0 ? ' ↑' : ' ↓') : ''}</button></th>`).join('')}</tr></thead>
		<tbody>${slice.map((i) => {
			const del = draft.deletes.has(i);
			return `<tr class="${del ? 'deleted' : ''} ${view.mark === i ? 'marked' : ''}"><td class="pin"><label class="check"><input type="checkbox" data-del="${i}" ${del ? 'checked' : ''} aria-label="Delete row ${i}"><span class="mono" title="${esc(T.row_ids[i - 1])}">${String(i).padStart(4, '0')}</span></label></td>${T.columns.map((_, c) => cell(i, c)).join('')}</tr>`;
		}).join('')}
		${last ? draft.adds.map((r, k) => `<tr class="added"><td class="pin"><button class="btn small" data-editadd="${k}">Edit…</button> <button class="btn small" data-unadd="${k}">Remove</button> <span class="caption">new</span></td>${T.columns.map((c) => `<td><div>${esc(r[c] || '')}</div></td>`).join('')}</tr>`).join('') : ''}
		</tbody></table></div>${idx.length ? '' : '<p class="caption">No row matches.</p>'}
		<div class="bar"><span class="caption">${plural(idx.length, 'row')}${pages > 1 ? ` · page ${view.page + 1} of ${pages} <button class="btn" id="prev" ${view.page ? '' : 'disabled'}>Previous</button> <button class="btn" id="next" ${view.page < pages - 1 ? '' : 'disabled'}>Next</button>` : ''}</span>
			<span class="row-actions"><span class="caption">${draftSize() ? `${draft.edits.size} changed · ${draft.deletes.size} to delete · ${draft.adds.length} to add` : 'No changes'}</span>
			<button class="btn" id="rejectsel" ${draft.deletes.size && !draft.edits.size && !draft.adds.length ? '' : 'disabled'} title="Remove the ticked rows and archive them with a reason">Reject ticked rows…</button>
			<button class="btn" id="drop" ${draftSize() ? '' : 'disabled'}>Drop changes</button><button class="btn primary" id="save" ${draftSize() ? '' : 'disabled'}>Review changes…</button></span></div>`;
	if ($('#b0')) $('#b0').onclick = () => go(view.from);
	$('#b1').onclick = () => go({ name: 'database' });
	$('#b2').onclick = () => go({ name: 'analyte', root: 'database', analyte: view.analyte });
	const turn = (by) => { view.page += by; view.at = null; redrawTable(); $('.grid-wrap').scrollTop = 0; };
	if ($('#prev')) $('#prev').onclick = () => turn(-1);
	if ($('#next')) $('#next').onclick = () => turn(1);
	$('#t-find').oninput = () => { view.find = $('#t-find').value; view.page = 0; redrawTable(); };
	for (const el of main.querySelectorAll('[data-sort]')) el.onclick = () => {
		const c = Number(el.dataset.sort);
		view.sort = view.sort?.c !== c ? { c, dir: 1 } : view.sort.dir > 0 ? { c, dir: -1 } : null;       // up, down, as in the table
		view.page = 0;
		redrawTable();
	};
	$('#drop').onclick = () => {
		const old = draft;
		draft = newDraft();
		view.note = '';
		storeDraft();
		redrawTable();
		toast(`${plural(old.edits.size + old.deletes.size + old.adds.length, 'change')} dropped`, () => { if (view.name !== 'table' || draftSize()) throw new Error('The table was left or changed since.'); draft = old; storeDraft(); redrawTable(); });
	};
	$('#add').onclick = () => rowSheet();
	$('#screen').onclick = () => (draftSize() ? alertSheet('Save or drop your changes first', 'The screening works on the table as it is saved.') : screenTable(view.analyte, view.file, reloadTable));
	$('#rejectsel').onclick = () => rejectTickedSheet(reloadTable);
	$('#deltable').onclick = () => review({ op: 'delete_table', analyte: view.analyte, file: view.file }, { danger: true, confirmLabel: 'Delete table', after: () => go({ name: 'analyte', root: 'database', analyte: view.analyte }) });
	$('#save').onclick = saveDraft;
	const grid = $('.grid-wrap');
	grid.onclick = (e) => { const el = e.target.closest('td.cell'); if (el) { focusCell(el); editCell(Number(el.dataset.row), Number(el.dataset.col)); } };
	grid.onkeydown = (e) => {
		const el = e.target.closest('td.cell');
		if (!el || e.target !== el) return;
		const step = { ArrowLeft: () => el.previousElementSibling, ArrowRight: () => el.nextElementSibling, ArrowUp: () => el.parentElement.previousElementSibling?.children[el.cellIndex], ArrowDown: () => el.parentElement.nextElementSibling?.children[el.cellIndex] }[e.key];
		if (step) { e.preventDefault(); const to = step(); if (to?.classList.contains('cell')) focusCell(to); }
		else if (e.key === 'Enter' || e.key === 'F2') { e.preventDefault(); editCell(Number(el.dataset.row), Number(el.dataset.col)); }
	};
	for (const el of main.querySelectorAll('[data-del]')) el.onchange = () => { const i = Number(el.dataset.del); el.checked ? draft.deletes.add(i) : draft.deletes.delete(i); storeDraft(); redrawTable(); };
	for (const el of main.querySelectorAll('[data-unadd]')) el.onclick = () => { draft.adds.splice(Number(el.dataset.unadd), 1); storeDraft(); redrawTable(); };
	for (const el of main.querySelectorAll('[data-editadd]')) el.onclick = () => rowSheet(Number(el.dataset.editadd));
	if (view.goto) {
		const el = main.querySelector(`td.cell[data-row="${view.goto}"]`);
		view.goto = 0;
		if (el) requestAnimationFrame(() => { el.scrollIntoView({ block: 'center', inline: 'nearest' }); focusCell(el); });
	}
}
function focusCell(el) {
	const before = main.querySelector('td.cell[tabindex="0"]');
	if (before) before.tabIndex = -1;
	el.tabIndex = 0;
	view.at = [Number(el.dataset.row), Number(el.dataset.col)];
	el.focus();
}

function rejectTickedSheet(after) {
	const reasons = [['wrong_analyte', 4, 'The source did not measure this analyte'], ['wrong_document', 5, 'The cited file is not the article'], ['out_of_scope', 10, 'Out of scope (not analytical interference or pre-analytical error)'],
		['animal_study', 21, 'Animal study: the specimen is not human'], ['specimen_mismatch', 22, 'The specimen is not the one the analyte is defined for'], ['other', 0, 'Other reason (describe below)']];
	const rows = [...draft.deletes].sort((a, b) => a - b);
	openSheet(`<h2>Reject ${plural(rows.length, 'row')}</h2><p class="caption">The rows are removed from the table and archived in full, with this reason, in meta/rejected_rows.csv. Plain deletion (Review changes) does not archive.</p>
		<div class="field"><label for="why">Reason</label><select id="why">${reasons.map(([code, , title]) => `<option value="${code}">${esc(title)}</option>`).join('')}</select></div>
		<div class="field"><label for="note">Note (what you found)</label><input id="note" placeholder="e.g. the paper reports chloride, not pH"></div>
		<div class="sheet-actions"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ok">Review…</button></div>`);
	$('#ok').onclick = () => {
		const [code, no, title] = reasons.find((x) => x[0] === $('#why').value);
		const note = $('#note').value.trim();
		if (code === 'other' && !note) return alert('Please describe the reason.');
		const rejects = rows.map((row) => ({ row, criteria: no ? `${no} ${code}` : 'other', reason: note ? `${title}. ${note}` : title, decided: 'manual' }));
		const gone = rejects.length >= T.rows.length, { analyte } = view;
		review({ op: 'reject_rows', analyte: view.analyte, file: view.file, rejects }, { danger: true, confirmLabel: 'Reject and remove', after: gone ? () => go({ name: 'analyte', root: 'database', analyte }) : after });
	};
}

function editCell(i, c) {
	const key = `${i}|${c}`;
	const original = T.rows[i - 1][c];
	const current = draft.edits.has(key) ? draft.edits.get(key) : original;
	const col = T.columns[c];
	openSheet(`<p class="caption mono" style="margin:0">${esc(T.row_ids[i - 1])}</p><h2>${esc(col)}</h2>
		<p class="caption">${esc(T.definitions[col] || '')}</p>
		<div class="field"><label for="val">Value</label><textarea id="val" autofocus>${esc(current)}</textarea></div>
		<p class="caption">Stored value: “${esc(original.length > 200 ? original.slice(0, 200) + '…' : original)}”</p>
		<div class="sheet-actions"><button class="btn" id="nr">Set to “not reported”</button><span style="flex:1"></span><button class="btn" data-close>Cancel</button><button class="btn primary" id="ok">Keep change</button></div>`);
	$('#nr').onclick = () => ($('#val').value = NOT_REPORTED);
	$('#ok').onclick = () => {
		const v = $('#val').value;
		v === original ? draft.edits.delete(key) : draft.edits.set(key, v);
		storeDraft();
		closeSheet();
		redrawTable();
	};
}

/** A new row, or (k) a new row that is not saved yet, to be changed. */
function rowSheet(k = null) {
	const last = T.rows[T.rows.length - 1] || [];
	const old = k === null ? null : draft.adds[k];
	openSheet(`<h2>${old ? 'Change the new row' : 'Add an evidence row'}</h2><p class="caption">The row is added at the end of the table, so no existing row id changes. Values the source does not state are written as “${NOT_REPORTED}”.</p>
		${old ? '' : '<label class="check"><input type="checkbox" id="copy"> Start from the values of the last row</label>'}
		<div id="fields" style="display:grid;gap:10px;max-height:46vh;overflow:auto;padding-right:6px">${T.columns.map((c, i) => `<div class="field"><label for="f${i}" title="${esc(T.definitions[c] || '')}">${esc(c)}</label><input id="f${i}" value="${esc(old ? old[c] || '' : i === 0 ? last[0] || '' : NOT_REPORTED)}"></div>`).join('')}</div>
		<div class="sheet-actions"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ok">${old ? 'Keep change' : 'Add to changes'}</button></div>`);
	if (!old) $('#copy').onchange = (e) => T.columns.forEach((c, i) => ($(`#f${i}`).value = e.target.checked ? last[i] || '' : i === 0 ? last[0] || '' : NOT_REPORTED));
	$('#ok').onclick = () => {
		const row = {};
		T.columns.forEach((c, i) => (row[c] = $(`#f${i}`).value));
		if (old) draft.adds[k] = row; else draft.adds.push(row);
		storeDraft();
		closeSheet();
		if (!old) { view.find = ''; view.page = 1e9; }
		redrawTable();
		if (!old) $('.grid-wrap').scrollTop = 1e9;
	};
}

async function saveDraft() {
	const edits = [...draft.edits].map(([key, value]) => {
		const [row, c] = key.split('|').map(Number);
		return { row, column: T.columns[c], value };
	});
	const { analyte, file } = view;
	const ok = await review({ op: 'change_table', analyte, file, edits, deletes: [...draft.deletes], adds: draft.adds }, { danger: draft.deletes.size > 0, confirmLabel: 'Save on this Mac' });
	if (!ok) return;
	try {
		await reloadTable();
	} catch {
		go({ name: 'analyte', root: 'database', analyte });
	}
}

/* ------------------------------------------------------------------ importing a run */
async function importSheet(path, onlyNew = false) {
	const my = waitSheet('Reading the run…', 'Its extraction table is read from the archive.');
	let p;
	try {
		p = await api(`/api/run?path=${encodeURIComponent(path)}`);
	} catch (e) {
		if (my === sheetSeq) alertSheet('This run cannot be imported', e.message);
		return;
	}
	if (my !== sheetSeq) return;
	const NEW = '__new__';
	const problems = p.problems || [];
	const draw = () => {
		const at = $('#an') ? document.activeElement?.id : '';
		const folder = $('#an')?.value ?? p.analyte_folder ?? NEW;
		const isNewAnalyte = folder === NEW;
		const causes = isNewAnalyte ? [] : p.causes[folder] || [];
		const chosen = $('#cause')?.value ?? (isNewAnalyte ? NEW : p.interferent_key || NEW);
		const cause = causes.some((c) => c.key === chosen) ? chosen : NEW;
		const others = !isNewAnalyte && cause !== NEW ? (p.tables_by_cause[folder]?.[cause] || []) : [];
		const keep = (id, fallback) => esc($(`#${id}`)?.value ?? fallback ?? '');
		const known = others.length > 0 || (p.registered && !isNewAnalyte && cause !== NEW);          // the database has evidence for this cause
		const only = known && ($('#only')?.checked ?? onlyNew);
		openSheet(`<h2>${onlyNew ? 'Add the new rows of this run' : 'Import from the archive'}</h2>
			<p class="caption mono" style="margin:0">${esc(p.table)} · ${plural(p.rows, 'row')}</p>
			${p.deleted ? `<div class="note" id="deleted-before">This table was in the database and was deleted on ${esc(p.deleted)}. Importing it brings its rows back.</div>` : ''}
			<div class="field"><label for="an">Analyte (the run says “${esc(p.analyte_label)}”)</label><select id="an">
				${p.analytes.map((a) => `<option value="${esc(a.folder)}" ${a.folder === folder ? 'selected' : ''}>${esc(a.component)} · ${esc(a.system)} (APS ${esc(a.aps)} %)</option>`).join('')}
				<option value="${NEW}" ${isNewAnalyte ? 'selected' : ''}>New analyte…</option></select></div>
			${isNewAnalyte ? `<div class="two">
				<div class="field"><label for="folder">Folder name</label><input id="folder" placeholder="magnesium_serum" value="${keep('folder')}"></div>
				<div class="field"><label for="prefix">Short prefix for ids</label><input id="prefix" placeholder="mg" value="${keep('prefix')}"></div>
				<div class="field"><label for="component">Component</label><input id="component" value="${keep('component', p.analyte_label)}"></div>
				<div class="field"><label for="system">System / specimen</label><input id="system" placeholder="Serum" value="${keep('system')}"><span class="caption" id="system-hint"></span></div>
				<div class="field"><label for="kind">Kind of property</label><input id="kind" placeholder="Substance concentration" value="${keep('kind')}"></div>
				<div class="field"><label for="unit">Unit</label><input id="unit" placeholder="mmol/L" value="${keep('unit')}"></div>
				<div class="field"><label for="aps">APS, percent</label><input id="aps" value="${keep('aps', p.aps)}"></div>
				<div class="field"><label for="syn">Synonyms, separated by ;</label><input id="syn" value="${keep('syn')}"></div></div>` : ''}
			<div class="field"><label for="cause">Interference cause (the run says “${esc(p.interferent_label)}”)</label><select id="cause">
				${causes.map((c) => `<option value="${esc(c.key)}" ${c.key === cause ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}
				<option value="${NEW}" ${cause === NEW ? 'selected' : ''}>New cause…</option></select></div>
			${cause === NEW ? `<div class="two">
				<div class="field"><label for="key">Key</label><input id="key" value="${keep('key', p.new_key)}"></div>
				<div class="field"><label for="concept">Concept (links the cause across analytes)</label><input id="concept" list="concepts" value="${keep('concept', p.concept_guess)}"><datalist id="concepts">${p.concepts.map((c) => `<option value="${esc(c)}">`).join('')}</datalist></div></div>
				<div class="field"><label for="cname">Canonical name, in English</label><input id="cname" value="${keep('cname', p.new_name)}"></div>` : ''}
			${problems.length ? `<h3>${plural(problems.length, 'cell')} the database cannot read</h3>
				<p class="caption" style="margin:0">Say what each one should be; the archive's own table is not changed. A row you leave out later needs no correction.</p>
				<div class="srows" id="problems">${problems.map((x, i) => `<div class="srow">${x.choices?.length ? `<select id="fix${i}" aria-label="Row ${x.row}, ${esc(x.column)}"><option value="">Choose…</option>${x.choices.map((c) => `<option ${$(`#fix${i}`)?.value === c ? 'selected' : ''}>${esc(c)}</option>`).join('')}</select>` : `<input id="fix${i}" aria-label="Row ${x.row}, ${esc(x.column)}" value="${keep(`fix${i}`)}" placeholder="a number">`}<div><strong>Row ${x.row}</strong> · ${esc(x.column)}<div class="why">${esc(x.text)}</div></div></div>`).join('')}</div>` : ''}
			${known ? `<label class="check"><input type="checkbox" id="only" ${only ? 'checked' : ''}> Add only what is new: articles the database already has for this cause are left out, and no row in it is changed.</label>` : ''}
			${others.length && !only ? `<div class="note">This cause already has ${plural(others.length, 'other table')}: ${esc(others.join(', '))}. If they hold the same studies, the evidence would be counted twice.</div>
				<label class="check"><input type="checkbox" id="dup" ${$('#dup')?.checked ? 'checked' : ''}> They hold different studies. Import this as an additional table.</label>` : ''}
			<div class="sheet-actions"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ok">Screen and review…</button></div>`);
		$('#an').onchange = draw;
		$('#cause').onchange = draw;
		if ($('#only')) $('#only').onchange = draw;
		if (at) document.getElementById(at)?.focus();          // drawn again after a choice: the choice keeps the focus
		specimenHint('system', 'system-hint');
		$('#ok').onclick = () => {
			const v = (id) => $(`#${id}`)?.value.trim();
			const corrections = problems.map((x, i) => ({ row: x.row, column: x.column, value: v(`fix${i}`) || '' })).filter((x) => x.value);
			const op = { op: 'import', path, allow_duplicate: !!$('#dup')?.checked, ...(corrections.length ? { corrections } : {}) };
			if (isNewAnalyte) Object.assign(op, { analyte_folder: v('folder'), prefix: v('prefix'), component: v('component'), system: v('system'), kind_of_property: v('kind'), unit: v('unit'), aps: v('aps'), synonyms: v('syn') });
			else op.analyte_folder = folder;
			if (cause === NEW) Object.assign(op, { interferent_key: v('key'), interferent_name: v('cname'), concept: v('concept') });
			else op.interferent_key = cause;
			const missing = Object.entries(op).filter(([k, x]) => k !== 'synonyms' && (x === '' || x === undefined)).map(([k]) => k.replace(/_/g, ' '));
			if (missing.length) return alert(`Please fill in: ${missing.join(', ')}`);
			const target = { kind: 'run', path, analyte_folder: op.analyte_folder, component: op.component, prefix: op.prefix, synonyms: op.synonyms, aps: op.aps, system: op.system, interferent_key: op.interferent_key, concept: op.concept, corrections: op.corrections };
			if (only) return newRowsSheet(op, target);
			screenSheet(target, (rejects) => review({ ...op, rejects }, { confirmLabel: 'Import to this Mac' }), { intro: 'Rows that fail a rejection criterion are left out of the import and archived with their reasons. The rows that pass go into the database folder.' });
		};
	};
	draw();
}

/** Which articles of a run the database does not have yet. The user decides article by article; the
    rows that are taken are then screened like any other import. */
const NEW_STATES = {
	new: ['New articles', 'No row of this analyte comes from them.'],
	other_cause: ['In the database under another cause only', 'Their rows for this cause are new; a row with the very same numbers is left out.'],
	maybe: ['Probably in the database already', 'Year and title agree with an article under this cause, but the identifiers do not. Tick one only if it is another article.'],
	removed: ['Taken out of this table earlier', 'These rows were in the database and were removed. They stay out unless you tick them.'],
	covered: ['In the database already', 'The database has rows from these articles for this cause.']
};
async function newRowsSheet(op, target) {
	const back = sheetEl.open ? coverSheet() : null;
	const my = waitSheet('Comparing…', 'Looking for articles the database does not have yet.', back, true);
	let r;
	try {
		r = await api('/api/new_rows', { path: op.path, analyte_folder: op.analyte_folder, interferent_key: op.interferent_key, corrections: op.corrections });
	} catch (e) {
		if (my !== sheetSeq) return;
		if (back) { back(); sheetError('The comparison could not run', e.message); } else alertSheet('The comparison could not run', e.message);
		return;
	}
	if (my !== sheetSeq) return;
	const line = (a, i) => {
		const more = [a.same ? `${plural(a.same, 'row')} with the same numbers left out` : '', a.left_out_before ? `${plural(a.left_out_before, 'row')} rejected earlier` : '', a.db_rows ? `database: ${plural(a.db_rows, 'row')} in ${a.db_tables.join(', ')}` : ''].filter(Boolean).join(' · ');
		const text = `<div><div><strong>${esc(a.label || a.doi)}</strong></div><div class="why">${plural(a.free.length, 'row')} to add${more ? ` · ${esc(more)}` : ''}</div>${a.doi ? `<div class="ctx mono">${esc(a.doi)}</div>` : ''}</div>`;
		return `<label class="srow"><input type="checkbox" data-article="${i}" ${a.add ? 'checked' : ''} ${a.free.length ? '' : 'disabled'}>${text}</label>`;
	};
	const parts = Object.entries(NEW_STATES).map(([state, [title, why]]) => {
		const list = r.articles.map((a, i) => [a, i]).filter(([a]) => a.state === state);
		if (!list.length) return '';
		const body = `<p class="caption" style="margin:0 0 8px">${esc(why)}</p><div class="srows">${list.map(([a, i]) => line(a, i)).join('')}</div>`;
		return state === 'covered' ? `<details class="more"><summary>${esc(title)} (${list.length})</summary>${body}</details>` : `<h3>${esc(title)} <span class="muted" style="font-weight:400">(${list.length})</span></h3>${body}`;
	}).join('');
	openSheet(`<p class="caption" style="margin:0">Compared by article · nothing is changed yet</p><h2>${esc(r.label)}</h2>
		<p><strong>${plural(r.summary.rows, 'row')}</strong> from ${plural(r.summary.articles, 'article')}: <strong id="picked"></strong></p>
		${r.summary.new_rows ? '' : '<div class="note" id="nothing-new">Nothing in this run is new for the database. “Nothing to add” takes it off the list of waiting runs, until the run gets a newer table.</div>'}
		${parts}
		<div class="sheet-actions">${back ? '<button class="btn" id="back-to-form">Back</button><span style="flex:1"></span>' : ''}<button class="btn" data-close>Cancel</button>${r.summary.new_rows ? '' : '<button class="btn" id="taken">Nothing to add</button>'}<button class="btn primary" id="ok">Screen and review…</button></div>`, true);
	if (back) $('#back-to-form').onclick = back;
	const picked = () => new Set([...sheetBody.querySelectorAll('[data-article]')].filter((el) => el.checked).flatMap((el) => r.articles[Number(el.dataset.article)].free));
	const count = () => { const n = picked().size; $('#picked').textContent = `${plural(n, 'row')} will be added`; $('#ok').disabled = !n; };
	for (const el of sheetBody.querySelectorAll('[data-article]')) el.onchange = count;
	count();
	if ($('#taken')) $('#taken').onclick = async () => {
		try {
			await api('/api/taken', { path: op.path, analyte_folder: op.analyte_folder, interferent_key: op.interferent_key });
		} catch (e) {
			return sheetError('This could not be noted', e.message);
		}
		closeSheet();
		refresh();
		toast('Noted: nothing to add from this run', async () => { await api('/api/untake', { path: op.path }); refresh(); });
	};
	$('#ok').onclick = () => {
		const take = picked();
		const leave_out = Array.from({ length: r.summary.rows }, (_, i) => i + 1).filter((n) => !take.has(n));
		screenSheet({ ...target, leave_out }, (rejects) => review({ ...op, add_only: true, leave_out, rejects }, { confirmLabel: 'Add to this Mac' }), { intro: 'Only the rows that would be added are screened. Rows that fail a rejection criterion are left out and archived with their reasons.' });
	};
}

/** Import the new runs that need no decision beyond names in one step: one review, one build, one commit. */
async function importManySheet() {
	const my = waitSheet('Looking at the new runs…', 'Every one is read and screened; this takes some seconds.', null, true);
	let r;
	try {
		r = await api('/api/import_candidates');
	} catch (e) {
		if (my === sheetSeq) alertSheet('The runs could not be read', e.message);
		return;
	}
	if (my !== sheetSeq) return;
	openSheet(`<p class="caption" style="margin:0">Nothing is changed yet</p><h2>Import several runs</h2>
		<p class="caption">Rows that fail an automatic criterion are left out and archived with their reasons. To decide row by row, import a run by itself.</p>
		${r.runs.length ? `<div class="srows" style="max-height:52vh">${r.runs.map((x, i) => `<div class="srow"><input type="checkbox" id="m${i}" data-pick="${i}" aria-label="Import ${esc(x.interferent_name)}" checked><div><label for="m${i}"><strong>${esc(x.component)} · ${esc(x.new_cause ? x.interferent : x.interferent_name)}</strong></label> · ${plural(x.rows, 'row')}${x.rejects.length ? `, <span class="why">${plural(x.rejects.length, 'row')} left out by the criteria</span>` : ''}${x.to_check ? `, ${int(x.to_check)} to look at (taken)` : ''}
			${x.new_cause ? `<div class="two" style="margin-top:6px"><div class="field"><label for="n${i}">Canonical name, in English</label><input id="n${i}" value="${esc(x.interferent_name)}"></div><div class="field"><label for="c${i}">Concept (links the cause across analytes)</label><input id="c${i}" list="concepts" value="${esc(x.concept)}"></div></div>` : ''}
			<div class="ctx mono">${esc(x.table)}</div></div></div>`).join('')}</div><datalist id="concepts">${r.concepts.map((c) => `<option value="${esc(c)}">`).join('')}</datalist>` : '<div class="empty">No run can be imported without a decision of yours.</div>'}
		${r.single.length ? `<details class="more" ${r.runs.length ? '' : 'open'}><summary>${plural(r.single.length, 'run')} to import one by one</summary><ul class="where" style="margin-top:8px">${r.single.map((x) => `<li>${esc(x.analyte)} · ${esc(x.interferent)}: ${esc(x.why)}</li>`).join('')}</ul></details>` : ''}
		<div class="sheet-actions"><button class="btn" data-close>Cancel</button>${r.runs.length ? '<button class="btn primary" id="ok">Review…</button>' : ''}</div>`, true);
	if (!r.runs.length) return;
	const picks = [...sheetBody.querySelectorAll('[data-pick]')];
	const count = () => { $('#ok').disabled = !picks.some((el) => el.checked); };
	for (const el of picks) el.onchange = count;
	$('#ok').onclick = () => {
		const runs = picks.filter((el) => el.checked).map((el) => {
			const i = el.dataset.pick, x = r.runs[Number(i)];
			return x.new_cause ? { ...x, interferent_name: $(`#n${i}`).value.trim(), concept: $(`#c${i}`).value.trim() } : x;
		});
		if (runs.some((x) => !x.interferent_name || (x.new_cause && !x.concept))) return sheetError('Something is missing', 'Every new cause needs a name and a concept.');
		review({ op: 'import_many', runs }, { confirmLabel: 'Import to this Mac' });
	};
}

/* ------------------------------------------------------------------ plan usage and completion (both search sections) */
let GQUOTA = null;
let GQUOTA_LOADING = false;
const isGeminiModel = (m) => String(m || '').trim().toLowerCase().startsWith('gemini-');
/** How full the account's usage windows are (Claude Code or Gemini via Antigravity CLI). */
function usageCard(q, { provider = 'claude', gq = GQUOTA, agyInstalled = false, loading = GQUOTA_LOADING } = {}) {
	const clock = (t) => {
		const s = String(t || '');
		return esc(/^\d{4}-\d{2}-\d{2}T/.test(s) ? s.replace('T', ' ').slice(5, 16) : s);
	};
	const fmtAge = (m) => (m === null || m === undefined ? '' : m < 2 ? 'just now' : m < 120 ? `${m} min ago` : `${Math.round(m / 60)} h ago`);
	if (provider === 'gemini') {
		const head = `<div class="where" style="display:flex;align-items:center;justify-content:space-between;gap:8px"><span>Plan usage · Gemini (Google AI Pro)</span>${agyInstalled ? `<button type="button" class="btn small" id="refresh-gquota" ${loading ? 'disabled' : ''}>${loading ? 'Checking…' : 'Refresh'}</button>` : ''}</div>`;
		if (!agyInstalled) {
			return `<div class="card usage" id="usage">${head}<p class="caption" style="margin:0">Antigravity CLI (agy) is not installed on this Mac. Run <span class="mono">manager/setup_antigravity.sh</span> to view your 5-hour and weekly Google AI Pro quota.</p></div>`;
		}
		if (loading && !gq?.windows?.length) {
			return `<div class="card usage" id="usage">${head}<p class="caption" style="margin:0"><span class="spin"></span>Checking Gemini 5-hour and weekly quota via Antigravity CLI…</p></div>`;
		}
		if (!gq?.windows?.length) {
			return `<div class="card usage" id="usage">${head}<p class="caption" style="margin:0">${gq?.error ? esc(gq.error) : 'Not checked yet. Click Refresh to read your 5-hour and weekly Gemini quota from Antigravity CLI.'}</p></div>`;
		}
		const age = fmtAge(gq.minutes_ago);
		return `<div class="card usage" id="usage">${head}<div class="rows">${gq.windows
			.map((w) => {
				const rem = w.remaining !== undefined ? w.remaining : Math.max(0, 100 - (w.percent || 0));
				return w.reset_passed
					? `<span>${esc(w.label)}</span><div class="meter"><span style="width:0%"></span></div><span class="v">has reset since (was ${int(w.percent)} % used · ${int(rem)} % left)</span>`
					: `<span>${esc(w.label)}</span><div class="meter ${w.percent >= 100 ? 'full' : w.percent >= 80 ? 'high' : ''}" role="img" aria-label="${int(w.percent)} percent used, ${int(rem)} percent left"><span style="width:${Math.min(100, w.percent)}%"></span></div><span class="v"><strong>${int(w.percent)} %</strong> used · <strong>${int(rem)} %</strong> left${w.resets ? ` · resets ${clock(w.resets)}` : ''}</span>`;
			})
			.join('')}</div><p class="caption" style="margin:0">As Antigravity CLI last reported it${age ? `, ${age}` : ''}. Shared across Gemini models on your Google AI Pro/Ultra plan.${gq.refresh_error ? ` (${esc(gq.refresh_error)})` : ''}</p></div>`;
	}
	if (!q?.windows?.length) return `<div class="card usage" id="usage"><div class="where">Plan usage</div><p class="caption" style="margin:0">Not known yet. Claude Code reports it while a session runs; it is shown here from the first session on.</p></div>`;
	const age = fmtAge(q.minutes_ago);
	return `<div class="card usage" id="usage"><div class="where">Plan usage</div><div class="rows">${q.windows
		.map((w) => {
			const rem = w.remaining !== undefined ? w.remaining : Math.max(0, 100 - (w.percent || 0));
			return w.reset_passed
				? `<span>${esc(w.label)}</span><div class="meter"><span style="width:0%"></span></div><span class="v">has reset since (was ${int(w.percent)} %)</span>`
				: `<span>${esc(w.label)}</span><div class="meter ${w.percent >= 100 ? 'full' : w.percent >= 80 ? 'high' : ''}" role="img" aria-label="${int(w.percent)} percent used"><span style="width:${Math.min(100, w.percent)}%"></span></div><span class="v"><strong>${int(w.percent)} %</strong> used${w.resets ? ` · resets ${clock(w.resets)}` : ''} · ${int(rem)} % left</span>`;
		})
		.join('')}</div><p class="caption" style="margin:0">As Claude Code last reported it${age ? `, ${age}` : ''}. It is updated only while a session runs.</p></div>`;
}
function activeUsageContext() {
	const claudeQuota = view.name === 'discovery' ? D?.quota : R?.quota;
	const agyInstalled = !!(MODELS?.agy_installed || (view.name === 'discovery' ? D?.ready?.agy : R?.ready?.agy));
	const sel = $('#r-model')?.value;
	const fallbackModel = view.name === 'discovery' ? D?.run?.model : R?.sessions?.[0]?.model;
	const provider = isGeminiModel(sel !== undefined ? sel : fallbackModel) ? 'gemini' : 'claude';
	return { claudeQuota, agyInstalled, provider };
}
function redrawUsageCard() {
	const el = $('#usage');
	if (!el) return;
	const { claudeQuota, agyInstalled, provider } = activeUsageContext();
	el.outerHTML = usageCard(claudeQuota, { provider, gq: GQUOTA, agyInstalled, loading: GQUOTA_LOADING });
	bindUsageCard();
}
async function refreshGeminiQuota(fresh = true) {
	if (GQUOTA_LOADING) return;
	GQUOTA_LOADING = true;
	redrawUsageCard();
	try {
		GQUOTA = await api(`/api/quota/gemini${fresh ? '?fresh=1' : ''}`);
	} catch (e) {
		GQUOTA = { ...(GQUOTA || { windows: [] }), error: e.message };
	} finally {
		GQUOTA_LOADING = false;
		redrawUsageCard();
	}
}
function bindUsageCard() {
	const btn = $('#refresh-gquota');
	if (btn) btn.onclick = () => refreshGeminiQuota(true);
}
/** How many of the required steps are finished. A count of steps, not a forecast of time. */
function completionBlock(c, id = 'completion') {
	if (!c) return '';
	return `<div class="completion"${id ? ` id="${id}"` : ''}><div class="top"><strong>${int(c.percent)} % of the steps done</strong></div>
		<div class="meter" role="img" aria-label="${int(c.percent)} percent of the steps done"><span style="width:${c.percent}%"></span></div>
		<ul>${c.steps.map((s) => `<li class="${s.total && s.done >= s.total ? 'ok' : ''}">${s.total && s.done >= s.total ? '✓ ' : ''}${esc(s.label)}${s.note ? `: ${esc(s.note)}` : s.total > 1 || s.done < s.total ? `: ${int(s.done)} of ${int(s.total)}` : ''}</li>`).join('')}</ul></div>`;
}

/* ------------------------------------------------------------------ research (literature pipeline) */
let R = null; // readiness and the sessions, newest first
const STAGES = [['screening', 'Literature search'], ['download', 'Full texts'], ['conversion', 'PDF to text'], ['extraction', 'Extraction'], ['report', 'Report']];

/* The model list comes from the installed Claude Code itself (see /api/models), so it follows
   the Claude app's updates; which of them work for the account is learned by asking each once. */
let MODELS = null;
let modelTimer = null;
function modelOptions(selected) {
	const m = MODELS;
	const mark = (x) => (x.ok === true ? '  ✓' : x.ok === false ? '  — not available' : '');
	const opt = (x, label) => `<option value="${esc(x.id)}" ${x.id === selected ? 'selected' : ''} ${x.ok === false ? 'disabled' : ''} title="${esc(x.why || '')}">${esc(label)}${mark(x)}</option>`;
	const gModels = m.gemini_models || [];
	const agyModels = gModels.filter((x) => x.runtime === 'agy');
	const cliModels = gModels.filter((x) => x.runtime !== 'agy');
	const agyOpt = (x) => `<option value="${esc(x.id)}" ${x.id === selected ? 'selected' : ''} ${x.ok === false ? 'disabled' : ''} title="${esc(x.why || (!m.agy_installed ? 'Run manager/setup_antigravity.sh in Terminal to install Antigravity CLI (Google AI Pro quota, no API fee)' : 'Uses your Google AI Pro/Ultra subscription quota via Antigravity CLI (no API billing)'))}">${esc(x.label)}  ·  ${esc(x.id)}${!m.agy_installed ? '  (Antigravity CLI not installed)' : mark(x)}</option>`;
	const gOpt = (x) => `<option value="${esc(x.id)}" ${x.id === selected ? 'selected' : ''} ${x.ok === false ? 'disabled' : ''} title="${esc(x.why || (!m.gemini_installed ? 'Install Gemini CLI (brew install gemini-cli) to use legacy Gemini models' : ''))}">${esc(x.label)}  ·  ${esc(x.id)}${!m.gemini_installed ? '  (Gemini CLI not installed)' : mark(x)}</option>`;
	const known = !selected || [...m.aliases, ...m.models, ...gModels].some((x) => x.id === selected);
	return `<option value="">Default of your Claude Code settings</option>
			${known ? '' : `<option value="${esc(selected)}" selected>${esc(selected)}</option>`}
			<optgroup label="Latest version of a family">${m.aliases.map((x) => opt(x, x.label)).join('')}</optgroup>
			<optgroup label="A specific version">${m.models.map((x) => opt(x, `${x.label}  ·  ${x.id}`)).join('')}</optgroup>
			${agyModels.length ? `<optgroup label="Gemini 4 · Antigravity CLI (AI Pro quota, no API fee)">${agyModels.map(agyOpt).join('')}</optgroup>` : ''}
			${cliModels.length ? `<optgroup label="Gemini (Gemini CLI)">${cliModels.map(gOpt).join('')}</optgroup>` : ''}`;
}
function modelField(selected) {
	const m = MODELS;
	const agyModels = (m.gemini_models || []).filter((x) => x.runtime === 'agy');
	const c = m.checking;
	const note = c.running
		? `<span class="spin"></span>Checking which models work for your account: ${c.done} of ${c.total}…`
		: m.checked_at
			? `Availability checked ${esc(m.checked_at.replace('T', ' ').slice(0, 16))}. ✓ works for your account.`
			: 'Not checked yet which of these work for your account.';
	return `<label for="r-model">Model</label>
		<select id="r-model" data-f="model">
			${modelOptions(selected)}
		</select>
		<span class="caption">${plural(m.models.length, 'model')} known to Claude Code ${esc(m.claude_version)}${agyModels.length ? ` · ${agyModels.length} Antigravity models (${m.agy_installed ? 'Antigravity CLI ready' : 'Antigravity CLI not installed'})` : ''}. ${note}
			${c.running ? '' : '<button type="button" class="linklike" id="check-models">Check which models work…</button>'}</span>`;
}
/* The effort levels map to Claude Code's --effort option and Gemini CLI's thinkingLevel/thinkingBudget. */
const EFFORTS = [['low', 'Low'], ['medium', 'Medium'], ['high', 'High'], ['xhigh', 'Extra high'], ['max', 'Maximum']];
const effortName = (v) => (EFFORTS.find(([k]) => k === v) || [])[1]?.toLowerCase() || v;
const effortOptions = (selected) => `<option value="">Default of your CLI settings</option>${EFFORTS.map(([v, l]) => `<option value="${v}" ${v === selected ? 'selected' : ''}>${l}</option>`).join('')}`;
function effortField(selected) {
	return `<div class="field"><label for="r-effort">Effort</label>
		<select id="r-effort" data-f="effort">
			${effortOptions(selected)}
		</select>
		<span class="caption">How much the model reasons at each step (Claude --effort / Gemini thinkingLevel &amp; thinkingBudget). Higher is more careful and takes longer.</span></div>`;
}
function bindModelField() {
	const sel = $('#r-model');
	if (sel) {
		sel.onchange = () => {
			redrawUsageCard();
			const { provider, agyInstalled } = activeUsageContext();
			if (provider === 'gemini' && agyInstalled && !GQUOTA?.windows?.length && !GQUOTA_LOADING) {
				refreshGeminiQuota(true);
			}
		};
	}
	const b = $('#check-models');
	if (!b) return;
	b.onclick = () => {
		const n = MODELS.aliases.length + MODELS.models.length;
		openSheet(`<h2>Check which models work</h2>
			<p>Each of the ${n} models is asked for a one-word answer through your Claude account. This takes a minute or two and uses a very small amount of your usage. Models that do not answer are marked as not available and cannot be chosen.</p>
			<div class="sheet-actions"><button class="btn" data-close>Cancel</button><button class="btn primary" id="go-check">Check</button></div>`);
		$('#go-check').onclick = async () => {
			closeSheet();
			try {
				MODELS = await api('/api/models/check', {});
			} catch (e) {
				return alertSheet('The check could not start', e.message);
			}
			pollModels();
		};
	};
}
async function pollModels() {
	clearTimeout(modelTimer);
	try {
		MODELS = await api('/api/models');
	} catch {
		return;
	}
	const box = $('#model-box');
	if (box) {
		const selected = $('#r-model')?.value || '';
		const focused = document.activeElement?.id === 'r-model';
		box.innerHTML = modelField(selected);        // only this field is redrawn; what you type elsewhere stays
		bindModelField();
		if (focused) $('#r-model').focus();
	}
	if (MODELS.checking.running) modelTimer = setTimeout(pollModels, 2000);
}

let REFETCH_SEEN = null;
const SESSION_TITLE = { running: '<span class="spin"></span>Session running', done: 'Session finished', stopped: 'Session stopped' };
const OPEN_LOGS = new Map();     // session id -> whether its messages are unfolded, once the user chose

/* One session as a card. `only`: it is the only one, so its messages are unfolded. */
function sessionCard(se, { only, fetching, refetchNote }) {
	const running = se.state === 'running';
	const run = se.run;
	const stageChip = (key, label) => {
		let st = run?.stages?.[key];
		const closed = /^completed/.test(st || '');          // "completed (with missing)" is a finished download too
		if (key === 'download' && run?.total) st = `${run.downloaded ?? 0} of ${run.total}${closed && (run.downloaded ?? 0) < run.total ? ' obtained, download finished' : ''}`;
		if (key === 'report' && /report ready/.test(run?.status || '')) st = 'completed';
		return `<span class="chip ${st === 'completed' || closed ? 'ok' : st ? 'new' : ''}">${label}${st ? `: ${esc(st)}` : ''}</span>`;
	};
	const auto = se.auto || {};
	const open = OPEN_LOGS.get(se.id) ?? only;
	const waits = !running && ['wait', 'continue'].includes(auto.action);
	return `<div class="card session" data-session="${esc(se.id)}" data-state="${esc(se.state)}">
		<h3>${esc(se.analyte || '')}${se.interferent ? ` · ${esc(se.interferent)}` : ''} <span class="chip ${running ? 'new' : se.state === 'done' ? 'ok' : 'warn'}">${SESSION_TITLE[se.state] || 'Session ended without a result'}</span></h3>
		<p class="caption">${se.params.continue_run ? `Continuing ${esc(se.params.continue_run)}` : `APS ${esc(se.params.aps)}`} · model ${esc(se.model)} · effort ${esc(effortName(se.effort))} · started ${esc(se.started.replace('T', ' ').slice(0, 16))}${run ? ` · folder <span class="mono">${esc(run.folder)}</span>` : ''}</p>
		<div class="steps">${STAGES.map(([k, l]) => stageChip(k, l)).join('')}${run?.md_running ? '<span class="chip new">converting PDFs…</span>' : ''}${run?.queued ? '<span class="chip new">waiting for Firefox</span>' : ''}</div>
		${completionBlock(se.completion, '')}
		<details class="messages" ${open ? 'open' : ''}><summary>Steps and messages of the session</summary><pre class="live">${esc(se.lines.join('\n\n')) || 'Starting…'}</pre></details>
		${!running && (auto.text || auto.off) ? `<div class="note auto-note" style="margin-top:12px">${esc(auto.text || 'Continuing by itself is switched off for this run.')}${auto.count ? ` Continued by the manager ${esc(auto.count)} of at most ${esc(auto.limit)} times.` : ''}
			${auto.action === 'continue' ? ' The manager starts the session as soon as there is room, usually within a minute.' : ''}
			${run?.run_id && ['wait', 'continue', 'needs_user'].includes(auto.action) ? ' <button type="button" class="btn" data-now>Continue now</button>' : ''}
			${run?.run_id && waits ? ' <button type="button" class="linklike" data-auto="off">Do not continue by itself</button>' : ''}${auto.off ? ' <button type="button" class="linklike" data-auto="on">Continue by itself again</button>' : ''}</div>` : ''}
		<div class="row-actions" style="margin-top:12px">
			${running ? '<button class="btn danger" data-stop>Stop the session…</button>' : '<button class="btn" data-toarchive>Open “New from archive”</button>'}
			${!running && run?.missing && !fetching(run.run_id) ? `<button class="btn" data-refetch="${esc(run.run_id)}" data-model="${esc(se.params.model || '')}" data-effort="${esc(se.params.effort || '')}">Try the ${plural(run.missing, 'missing full text')} again…</button>` : ''}
			${!running && run?.run_id ? `<button class="btn" data-again="${esc(run.run_id)}">Search again…</button>` : ''}
			${refetchNote(run?.run_id) ? `<span class="chip refetch-note ${fetching(run.run_id) ? 'new' : ''}">${refetchNote(run.run_id)}</span>` : ''}
			${!running && !waits ? '<button class="btn" data-remove title="Takes the session off this list. The run stays in the archive.">Remove from this list</button>' : ''}
			${se.result ? '<span class="caption" title="Counted against the limits of your Claude plan (the bars above). Nothing is charged per session.">Uses your Claude plan · no extra charge</span>' : ''}
		</div></div>`;
}

async function researchView(started = false) {
	clearTimeout(researchTimer);
	// a search was started from the form: its fields are emptied now, not when the answers arrive, so
	// that what is typed for the next search meanwhile is kept (model and effort stay as chosen)
	if (started) for (const el of main.querySelectorAll('input[data-f]')) el.value = '';
	const typed = () => (!$('#start') ? null : Object.fromEntries([...main.querySelectorAll('[data-f]')].map((el) => [el.dataset.f, el.value])));
	let form = typed();
	const prefill = view.prefill;
	if (prefill) {
		form = { ...prefill };               // handed over from an interference list: taken once, then the form is the user's
		view.prefill = null;
	}
	try {
		[R, MODELS] = await Promise.all([api('/api/research'), MODELS && !MODELS.checking.running ? MODELS : api('/api/models')]);
	} catch (e) {
		if (view.name !== 'research') return;
		if ($('#rs-top')) {                                // one answer did not come: what is on screen stays, and it is asked again
			if (!$('#rs-lost')) $('#rs-top').insertAdjacentHTML('beforebegin', `<div class="note" id="rs-lost" style="margin-bottom:14px">The last update did not arrive (${esc(e.message)}); asking again…</div>`);
			if (prefill) view.prefill = prefill;
			researchTimer = setTimeout(() => view.name === 'research' && researchView(), 5000);
			return;
		}
		main.innerHTML = `<div class="empty">${esc(e.message)}<br><br><button class="btn primary" id="again">Try again</button></div>`;
		$('#again').onclick = () => researchView();
		if (prefill) view.prefill = prefill;
		return;
	}
	$('#n-research').textContent = R.running || '';
	if (view.name !== 'research') return;
	// a session began or ended, or a repeated download went on: the list of the archive changed too
	const moved = JSON.stringify([R.refetch || {}, R.sessions.map((x) => [x.id, x.state])]);
	if (archive && REFETCH_SEEN !== null && REFETCH_SEEN !== moved) {
		try { archive = await api('/api/archive'); } catch { /* the next look shows it */ }
		if (view.name !== 'research') return;
	}
	REFETCH_SEEN = moved;
	if (!prefill && form) form = typed() || form;        // what was typed while the answers were on their way counts
	const rd = R.ready;
	const se = R.sessions[0];                            // the newest session
	const check = (ok, yes, no) => `<li><span class="dot ${ok ? '' : 'warn'}"></span>${ok ? yes : no}</li>`;
	const running = R.running > 0;
	const full = R.running >= R.limit;                   // no room for another session
	const busyRuns = new Set(R.sessions.filter((x) => x.state === 'running').map((x) => x.run?.run_id || x.params.continue_run));
	const unfinished = (archive || []).filter((r) => r.run_id && (r.status === 'no_table' || ((r.unfinished || r.report_pending) && r.status !== 'imported')) && !busyRuns.has(r.run_id));
	// runs with a table whose full texts did not all arrive: they can be tried again at any time
	const refetch = R.refetch || {};
	const fetching = (id) => ['fetching', 'waiting'].includes(refetch[id]?.state);
	// every earlier search, newest first; of the same analyte and interferent the newest stands for all
	const pairs = new Map();
	for (const r of [...(archive || [])].filter((x) => x.run_id && x.analyte && x.interferent && typeof x.aps === 'number').sort((x, y) => String(y.created || '').localeCompare(String(x.created || '')))) {
		const k = `${plainName(r.analyte)}|${plainName(r.interferent)}`;
		if (pairs.has(k)) pairs.get(k).push(r); else pairs.set(k, [r]);
	}
	const past = [...pairs.values()].flat();
	const refetchNote = (id) => {
		const f = refetch[id];
		if (!f) return '';
		const when = esc(String(f.at || '').replace('T', ' ').slice(0, 16));
		const news = plural(f.new || 0, 'new full text');
		return { fetching: `being fetched since ${when}`, waiting: `${news} arrived; a session reads ${f.new === 1 ? 'it' : 'them'} next`, ready: `${news} arrived: use Continue`, continued: `tried again ${when}: ${news}`, nothing: `tried again ${when}: nothing new` }[f.state] || '';
	};
	// where each session's messages were scrolled to; one that was at its end stays at its end
	const place = markPlace();
	const logs = new Map([...main.querySelectorAll('.session')].map((el) => { const l = $('.live', el); return [el.dataset.session, l.scrollTop + l.clientHeight >= l.scrollHeight - 30 ? null : l.scrollTop]; }));
	const field = (id, key, label, placeholder = '', cls = '') => `<div class="field ${cls}"><label for="${id}">${label}</label><input id="${id}" data-f="${key}" placeholder="${esc(placeholder)}" value="${esc(form?.[key] || '')}"></div>`;
	const top = `<div class="card" style="margin-bottom:20px"><ul class="checks">
			${check(!!rd.claude, 'Claude Code is available', 'Claude Code was not found (open the Claude desktop app once)')}
			${rd.claude ? signinCheck(rd) : ''}
			${check(rd.archive_tool, 'The archive tool is in place', 'The archive tool was not found in the archive folder')}
			${check(rd.firefox_polling, 'Firefox is watching the download queue', rd.firefox_minutes_ago === null ? 'Firefox has not been seen: open it and sign in with university access' : `Firefox last answered ${esc(rd.firefox_minutes_ago)} min ago: open it and sign in with university access`)}
			${rd.firefox_problem ? check(false, '', `Full-Text Fetcher reports: ${esc(rd.firefox_problem)}`) : ''}
			${check(rd.converter_ready, 'The PDF to Markdown converter is ready', 'The PDF to Markdown converter is not ready')}
		</ul></div>
		${usageCard(R.quota, { provider: isGeminiModel(form?.model ?? se?.model) ? 'gemini' : 'claude', gq: GQUOTA || R.gemini_quota, agyInstalled: !!(MODELS?.agy_installed || rd.agy), loading: GQUOTA_LOADING })}
		${(R.problems || []).length ? `<div class="note" id="background-errors" style="margin-bottom:20px"><strong>Something the manager tries by itself did not work</strong>${R.problems.map((x) => `<div>${esc(x.where)}: ${esc(x.text)} <span class="caption">(${whenOf(x.at)}; tried again by itself)</span></div>`).join('')}</div>` : ''}
		${(R.queue || []).length ? `<div class="section" style="margin-top:0;margin-bottom:20px" id="queue"><h2>Waiting list (${R.queue.length})</h2><p class="caption">These searches start by themselves, the first one first, as soon as there is room and usage left, as long as the manager is open.</p><div class="list">${R.queue.map((x) => `<div class="item"><div class="grow"><div class="t">${esc(x.analyte)} · ${esc(x.interferent)}</div><div class="s">APS ${esc(x.aps)} · model ${esc(x.model)} · effort ${esc(effortName(x.effort))}${x.error ? ` · could not start: ${esc(x.error)}` : ''}</div></div><button class="btn small" data-unqueue="${esc(x.id)}">Remove</button></div>`).join('')}</div></div>` : ''}
		${R.sessions.length ? `<div class="section" style="margin-top:0"><h2>Sessions${running ? ` <span class="caption" id="running-note">${R.running} of at most ${R.limit} running</span>` : ''}</h2>
			${R.sessions.map((x) => sessionCard(x, { only: R.sessions.length === 1, fetching, refetchNote })).join('')}</div>` : ''}`;
	const rest = `
		<div class="section"><h2>New search</h2>${full ? `<div class="note info" id="full-note" style="margin-bottom:12px">${R.limit === 1 ? `A session is running. ${esc(R.limit_note)}` : `${R.running} sessions are running, which is the most at once.`} A search you start now goes on the waiting list and begins by itself when one of them has ended.</div>` : running ? `<p class="caption" id="more-note">${R.limit - R.running} more can run beside ${R.running === 1 ? 'the running session' : 'the running sessions'}. Each works in a folder of its own; Firefox fetches for one after the other, and all use the same plan.</p>` : ''}${view.from ? `<div class="note" id="from-note" style="margin-bottom:12px;background:var(--new-bg);color:var(--text)">From the interference list of ${esc(view.from.analyte)}: ${esc(view.from.interferent)}. Check the two names (they also name the archive folder) and give the analytical performance specification. <button type="button" class="linklike" id="from-back">Back to the list</button></div>` : ''}<div class="card"><div class="form-grid">
			${field('r-an', 'analyte', 'Analyte (English; also names the folder)', 'Carboxyhemoglobin')}
			${field('r-in', 'interferent', 'Interferent (English)', 'methylene blue')}
			${field('r-aps', 'aps', 'Analytical performance specification', '%1')}
			<div class="field" id="model-box">${modelField(form?.model || '')}</div>
			${effortField(form?.effort || '')}
			${field('r-st', 'sample_type', 'Sample type (optional)', 'blood')}
			${field('r-dr', 'date_range', 'Date range (optional)', '2000-2026')}
			${field('r-pl', 'platforms', 'Platforms (optional)', '', 'full')}
			</div><div class="row-actions" style="margin-top:16px"><button class="btn primary" id="start">Review and start…</button><span class="caption">Nothing starts until you confirm.</span></div></div></div>
		${unfinished.length ? `<div class="section"><h2>Unfinished runs</h2><div class="list">${unfinished.map((r) => `<div class="item"><div class="grow"><div class="t">${esc(r.analyte || r.topic)} · ${esc(r.interferent || '')}</div><div class="s mono">${esc(r.run_id)}</div></div><span class="chip">${r.status === 'no_table' ? 'no extraction table yet' : r.unfinished ? 'extraction not finished' : 'report not written yet'}</span><button class="btn" data-continue="${esc(r.run_id)}" ${full ? 'disabled title="No room for another session right now"' : ''}>Continue…</button></div>`).join('')}</div></div>` : ''}
		${past.length ? `<div class="section" id="past"><h2>Past searches (${past.length})</h2>
			<p class="caption">Search again starts a new run for the same analyte and interferent. Articles the database already has are not extracted again; afterwards “Add new rows” puts only what is new into the database.</p>
			<div class="row-actions" style="margin-bottom:10px"><input id="past-find" placeholder="Find an analyte or interferent" value="${esc(view.pastFind || '')}" style="flex:0 1 340px;padding:8px 10px"><label class="check"><input type="checkbox" id="past-missing" ${view.pastMissing ? 'checked' : ''}> Only with missing full texts</label></div>
			<div class="list" data-keep="past" style="max-height:560px;overflow:auto">${past.map((r) => {
				const [cls, label] = RUN_CHIP[r.status] || ['', r.status];
				const f = r.fulltexts || {};
				const waits = (r.status === 'update' || (r.status === 'new' && r.cause_in_database));
				return `<div class="item" data-past data-words="${esc(plainName(`${r.analyte} ${r.interferent}`))}" data-missing="${f.missing ? 1 : ''}"><div class="grow"><div class="t">${esc(r.analyte)} · ${esc(r.interferent)}</div>
					<div class="s">${esc(String(r.created || '').slice(0, 10))} · APS ${esc(r.aps)} %${f.total ? ` · ${esc(f.downloaded)} of ${esc(f.total)} full texts` : ''}${refetchNote(r.run_id) ? ` · ${refetchNote(r.run_id)}` : ''}</div></div>
				<span class="chip ${cls}">${label}</span>
				${fetching(r.run_id) ? '<span class="chip new">fetching</span>' : f.missing ? `<button class="btn" data-refetch="${esc(r.run_id)}" title="Try the ${plural(f.missing, 'missing full text')} again; the literature is not searched again">Fetch missing…</button>` : ''}
				${f.new && !fetching(r.run_id) && r.status !== 'no_table' ? `<button class="btn" data-continue="${esc(r.run_id)}" ${full || busyRuns.has(r.run_id) ? 'disabled' : ''} title="${plural(f.new, 'full text')} arrived after the last table">Continue…</button>` : ''}
				${waits ? `<button class="btn" data-addnew="${esc(r.path)}">Add new rows…</button>` : ''}
				<button class="btn" data-again="${esc(r.run_id)}">Search again…</button></div>`;
			}).join('')}</div><p class="caption" id="past-none" hidden>No search matches.</p></div>` : ''}`;
	// while you type or choose in the form, only the sessions are redrawn; the form is left alone
	const inForm = $('#rs-rest')?.contains(document.activeElement) && /INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName);
	if (inForm && !prefill && !started && !!$('#full-note') === full) {
		$('#rs-lost')?.remove();
		$('#rs-top').innerHTML = top;
	} else {
		main.innerHTML = `<div class="head"><div><h1>Research</h1><p class="muted">Search the literature, fetch the full texts and extract the evidence table into the archive, with your Claude pipeline skill.</p></div></div>
			<div id="rs-top">${top}</div><div id="rs-rest">${rest}</div>`;
	}
	restorePlace(place);
	for (const el of main.querySelectorAll('.session')) {
		const id = el.dataset.session;
		const log = $('.live', el);
		log.scrollTop = logs.get(id) ?? log.scrollHeight;
		$('details', el).ontoggle = (e) => { OPEN_LOGS.set(id, e.target.open); if (e.target.open) log.scrollTop = log.scrollHeight; };
	}
	const idOf = (el) => el.closest('.session').dataset.session;
	const act = async (path, body, title) => {
		try {
			await api(path, body);
		} catch (err) {
			alertSheet(title, err.message);
		}
		researchView();
	};
	for (const el of main.querySelectorAll('[data-auto]')) el.onclick = () => act('/api/research/auto', { id: idOf(el), off: el.dataset.auto === 'off' }, 'This could not be changed');
	for (const el of main.querySelectorAll('[data-now]')) el.onclick = () => { el.disabled = true; act('/api/research/continue_now', { id: idOf(el) }, 'The session could not start'); };
	for (const el of main.querySelectorAll('[data-remove]')) el.onclick = async () => {
		const id = idOf(el);
		await act('/api/research/remove', { id }, 'The session could not be removed');
		if (!sheetEl.open) toast('Removed from this list', async () => { await api('/api/research/restore', { id }); if (view.name === 'research') researchView(); });
	};
	for (const el of main.querySelectorAll('[data-unqueue]')) el.onclick = () => act('/api/research/unqueue', { id: el.dataset.unqueue }, 'It could not be removed');
	for (const el of main.querySelectorAll('[data-stop]')) el.onclick = () => review({ op: 'research_stop', id: idOf(el) }, { danger: true, confirmLabel: 'Stop', after: () => researchView() });
	for (const el of main.querySelectorAll('[data-toarchive]')) el.onclick = () => whileBusy(el, 'Opening…', async () => { await refresh(); go({ name: 'archive' }); });
	// a run that was worked on before is offered with the model and effort it had; both can be changed in the plan
	const before = (id) => ({ model: R.choices?.[id]?.model ?? ($('#r-model')?.value || ''), effort: R.choices?.[id]?.effort ?? ($('#r-effort')?.value || '') });
	const startOp = (op, fromForm = false) => review(op, { confirmLabel: 'Start', choose: !fromForm, after: () => { view.from = null; return view.name === 'research' ? researchView(fromForm) : go({ name: 'research' }); } });
	if ($('#start')) $('#start').onclick = () => startOp({ op: 'research', ...Object.fromEntries([...main.querySelectorAll('[data-f]')].map((el) => [el.dataset.f, el.value.trim()])), ...(view.from ? { from_discovery: { id: view.from.id, interferent: view.from.name } } : {}) }, true);
	if ($('#from-back')) $('#from-back').onclick = () => go({ name: 'discovery', id: view.from.id });
	for (const el of main.querySelectorAll('[data-continue]')) el.onclick = () => startOp({ op: 'research', continue_run: el.dataset.continue, ...before(el.dataset.continue) });
	for (const el of main.querySelectorAll('[data-refetch]')) el.onclick = () => review({ op: 'refetch', run_id: el.dataset.refetch, ...before(el.dataset.refetch) }, { confirmLabel: 'Try again', choose: true, after: () => researchView() });
	for (const el of main.querySelectorAll('[data-again]')) el.onclick = () => startOp({ op: 'research', repeat_of: el.dataset.again, ...before(el.dataset.again) });
	for (const el of main.querySelectorAll('[data-addnew]')) el.onclick = () => importSheet(el.dataset.addnew, true);
	if ($('#past')) {
		const look = () => {
			view.pastFind = $('#past-find').value;
			view.pastMissing = $('#past-missing').checked;
			sift($('#past-find'), main.querySelectorAll('[data-past]'), $('#past-none'), (el) => !view.pastMissing || el.dataset.missing);
		};
		$('#past-find').oninput = look;
		$('#past-missing').onchange = look;
		look();
		restorePlace(place);                              // the list has its height again only now
	}
	if (R.gemini_quota?.windows?.length && !GQUOTA?.windows?.length) GQUOTA = R.gemini_quota;
	bindModelField();
	bindUsageCard();
	if (isGeminiModel($('#r-model')?.value ?? se?.model) && (MODELS?.agy_installed || rd.agy) && !GQUOTA?.windows?.length && !GQUOTA_LOADING) refreshGeminiQuota(true);
	if (MODELS?.checking.running) pollModels();
	// while a session runs, the view follows it; an open sheet is never disturbed
	if (running) researchTimer = setTimeout(function tick() { if (view.name !== 'research') return; if (sheetEl.open) researchTimer = setTimeout(tick, 4000); else researchView(); }, 4000);
	else if (rd.signin?.running) researchTimer = setTimeout(function tick() { if (view.name !== 'research') return; if (sheetEl.open) researchTimer = setTimeout(tick, 3000); else researchView(); }, 3000);
	// while the manager waits to continue the run by itself, look again now and then (not while the user is typing)
	else if (R.sessions.some((x) => ['wait', 'continue'].includes(x.auto?.action)) || Object.keys(refetch).some(fetching) || (R.queue || []).length) researchTimer = setTimeout(function tick() {
		if (view.name !== 'research') return;
		if (sheetEl.open) researchTimer = setTimeout(tick, 15000); else researchView();
	}, 15000);
}

/* ------------------------------------------------------------------ literature screening (interference discovery) */
let D = null; // readiness, every search, and the one shown in detail
const D_STATE = { running: ['new', 'running'], done: ['ok', 'finished'], stopped: ['warn', 'stopped'], failed: ['warn', 'ended with an error'], ended: ['warn', 'ended without a result'] };
const D_MODES = [
	['quick', 'Fast search', 'The open sweep and the core categories in both databases, one confirming round. About 15 to 30 minutes.'],
	['deep', 'Deep search', 'Every category in both databases, then each interferent on its own, repeated until nothing new turns up. One to two hours or more.']
];

const clipText = (t, n) => (String(t).length > n ? `${String(t).slice(0, n - 1)}…` : String(t));
/** What became of one interferent of a list: is there a research run for it in the archive, and
    is that run in the database? Matched on the names: the interferent has to be the same, the
    analyte the same or one name contained in the other ("oxygen saturation (blood)" and
    "Oxygen saturation"). A research started from the list is found by the names it was given. */
const plainName = (t) => String(t ?? '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
function researchMark(entry, analyte, runs, active = []) {
	const h = entry.handoff;
	const names = new Set([plainName(entry.interferent), h ? plainName(h.interferent) : ''].filter(Boolean));
	// the same analyte: the names agree once a qualifier in brackets is left out, so "oxygen
	// saturation (blood)" is "Oxygen saturation", but "Calcium" is not "Ionized calcium"
	const core = (t) => plainName(String(t ?? '').replace(/\([^)]*\)/g, ' '));
	const sameAnalyte = (t) => [analyte, h?.analyte].filter(Boolean).some((mine) => core(t) !== '' && core(t) === core(mine));
	const found = (runs || []).filter((r) => r.interferent && names.has(plainName(r.interferent)) && sameAnalyte(r.analyte || r.topic.split('__')[0]));
	const rank = { imported: 0, update: 1, new: 2, no_table: 3, rejected: 4, no_evidence: 5, invalid: 6, unreadable: 7 };
	found.sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9));
	const r = found[0];
	if (r && active.includes(r.run_id)) return { cls: 'new', text: 'research running', title: `${r.analyte || ''} · ${r.interferent} · ${r.run}`, done: r.status === 'imported' };
	if (r) {
		const label = { imported: ['ok', '✓ in the database'], update: ['new', 'in the archive, newer than the database'], new: ['new', 'in the archive, not imported'], no_table: ['warn', 'research unfinished'], rejected: ['warn', 'researched, every row rejected'], no_evidence: ['', 'searched, no evidence found'], invalid: ['warn', 'researched, table not importable'], unreadable: ['warn', 'its run cannot be read'] }[r.status] || ['', r.status];
		return { cls: label[0], text: label[1], title: `${r.analyte || ''} · ${r.interferent} · ${r.run}`, done: r.status === 'imported' };
	}
	if (h) return { cls: 'new', text: `research started ${String(h.at).replace('T', ' ').slice(5, 16)}`, title: `${h.analyte} · ${h.interferent}`, done: false };
	return null;
}

async function discoveryView(keepForm = false) {
	clearTimeout(discoveryTimer);
	const read = () => (!$('#d-start') ? null : { ...Object.fromEntries([...main.querySelectorAll('[data-f]')].map((el) => [el.dataset.f, el.value])), mode: main.querySelector('input[name=d-mode]:checked')?.value });
	let form = keepForm ? null : read();
	const open = Object.fromEntries([...main.querySelectorAll('details[data-k]')].map((el) => [el.dataset.k, el.open]));
	try {
		[D, MODELS] = await Promise.all([api(`/api/discovery${view.id ? `?id=${encodeURIComponent(view.id)}` : ''}`), MODELS && !MODELS.checking.running ? MODELS : api('/api/models')]);
	} catch (e) {
		if (view.name !== 'discovery') return;
		if ($('h1', main)?.textContent === 'Literature screening') {
			discoveryTimer = setTimeout(() => view.name === 'discovery' && discoveryView(keepForm), 5000);
			return;
		}
		main.innerHTML = `<div class="empty">${esc(e.message)}<br><br><button class="btn primary" id="again">Try again</button></div>`;
		$('#again').onclick = () => discoveryView();
		return;
	}
	// opened, or a research session began or ended: the list says what the archive holds for each interferent
	const active = JSON.stringify(D.researching || []);
	if (view.active !== active) {
		try { archive = await api('/api/archive'); view.active = active; } catch { /* the next look shows it */ }
		if (view.name !== 'discovery') return;
	}
	if (form) form = read() || form;                       // what was typed while the answer was on its way counts
	const anyRunning = D.runs.some((r) => r.state === 'running');
	$('#n-discovery').textContent = anyRunning ? '1' : '';
	if (view.name !== 'discovery') return;
	const rd = D.ready;
	const run = D.run;
	const running = run?.state === 'running';
	const check = (ok, yes, no) => `<li><span class="dot ${ok ? '' : 'warn'}"></span>${ok ? yes : no}</li>`;
	const place = markPlace();
	const sameRun = $('#run')?.dataset.id === run?.id;
	const liveBefore = sameRun && !!$('#live');
	const when = (t) => esc(String(t || '').replace('T', ' ').slice(0, 16));
	const pr = run?.progress || {};
	const stat = (label, v) => `<span class="chip ${v === null || v === undefined ? '' : 'new'}">${label}: ${v === null || v === undefined ? '–' : int(v)}</span>`;
	const gate = (c, label, good, bad) => (c ? `<details class="more" data-k="${label}" ${open[label] ? 'open' : ''}><summary><span class="chip ${c.ok ? 'ok' : 'warn'}">${c.ok ? '✓' : '!'} ${esc(label)}: ${c.ok ? good : bad}</span> details</summary><pre class="live short">${esc(c.text || '')}</pre></details>` : '');
	let table = '';
	if (run?.inventory.length) {
		let cat = null;
		const marks = run.inventory.map((e) => researchMark(e, run.analyte, archive, D.researching));
		const inDb = marks.filter((m) => m?.done).length, begun = marks.filter((m) => m && !m.done).length;
		table = `<p class="caption" id="d-handover" style="margin:0 0 8px">This list is the starting point, not database evidence: research each interferent on its own, then import that run. ${int(inDb)} of ${int(marks.length)} are in the database${begun ? `, ${int(begun)} more researched or under way` : ''}. <button type="button" class="linklike" id="research-several">Research several…</button></p>
			<div class="plain-wrap" data-keep="inventory"><table class="plain" id="inventory"><thead><tr><th>Interferent</th><th>Testing phase</th><th>Direction(s) reported</th><th>Methods / platforms affected</th><th class="num">Sources</th><th>Research</th></tr></thead><tbody>${run.inventory
			.map((e, i) => `${e.category !== cat ? `<tr class="cat"><td colspan="6">${esc((cat = e.category))}</td></tr>` : ''}<tr><td>${esc(e.interferent)}</td><td>${esc(e.phase)}</td><td>${esc(e.directions)}</td><td>${esc(e.methods)}</td><td class="num">${int(e.sources)}</td><td class="act">${marks[i] ? `<span class="chip ${marks[i].cls}" title="${esc(marks[i].title)}">${esc(marks[i].text)}</span>` : ''}<button class="btn small" data-research="${esc(e.interferent)}">Research…</button></td></tr>`)
			.join('')}</tbody></table></div>`;
	}
	const title = !run ? '' : running ? `<span class="spin"></span>Searching: ${esc(run.analyte)}` : `${esc(run.analyte)}: ${D_STATE[run.state][1]}`;
	const hasTable = !!run?.rows;
	const mode = form?.mode || '';
	main.innerHTML = `<div class="head"><div><h1>Literature screening</h1><p class="muted">Give an analyte. Your Claude interference discovery skill searches PubMed and Crossref for everything reported to interfere with its measurement and lists it with its sources.</p></div></div>
		${anyRunning ? `<div class="section" style="margin-top:0"><h2>New search</h2><p class="caption" id="d-busy">A search is running. A new one can be started when it has finished or been stopped.</p></div>` : `<div class="section" style="margin-top:0"><h2>New search</h2><div class="card"><div class="form-grid">
			<div class="field"><label for="d-an">Analyte</label><input id="d-an" data-f="analyte" placeholder="Creatinine" value="${esc(form?.analyte || '')}"></div>
			<div class="field" id="model-box">${modelField(form?.model || '')}</div>
			${effortField(form?.effort || '')}
			<div class="field full"><label>Search</label><div class="seg" role="radiogroup" aria-label="Search">${D_MODES.map(([v, l, t]) => `<label><input type="radio" name="d-mode" value="${v}" ${mode === v ? 'checked' : ''}><span><strong>${l}</strong><small>${t}</small></span></label>`).join('')}</div></div>
			<div class="field full"><label for="d-no">Note for the search (optional)</label><input id="d-no" data-f="notes" placeholder="e.g. serum and plasma only; total, not free" value="${esc(form?.notes || '')}"></div>
			</div><div class="row-actions" style="margin-top:16px"><button class="btn primary" id="d-start">Review and start…</button><span class="caption">Nothing starts until you confirm.</span></div></div></div>`}
		${D.runs.length ? `<div class="section" style="margin-bottom:20px"><h2>Searches</h2><div class="list" id="d-runs" data-keep="runs">${D.runs.map((r) => `<div class="item click" role="button" tabindex="0" data-run="${esc(r.id)}"><div class="grow"><div class="t">${esc(r.analyte)}</div><div class="s">${esc(r.mode_label)} · ${when(r.created)} · ${r.rows ? `${plural(r.interferents, 'interferent')}, ${plural(r.rows, 'evidence row')}` : 'no table yet'}</div></div>${r.id === run?.id ? '<span class="chip">shown above</span>' : ''}<span class="chip ${D_STATE[r.state][0]}">${D_STATE[r.state][1]}</span></div>`).join('')}</div></div>` : ''}
		<div class="card" style="margin-bottom:20px"><ul class="checks">
			${check(rd.claude, 'Claude Code is available', 'Claude Code was not found (open the Claude desktop app once)')}
			${rd.claude ? signinCheck(rd) : ''}
			${check(!!rd.skill, 'The interference discovery skill is installed', 'The interference discovery skill was not found on this Mac')}
		</ul></div>
		${usageCard(D.quota, { provider: isGeminiModel(form?.model ?? run?.model) ? 'gemini' : 'claude', gq: GQUOTA || D.gemini_quota, agyInstalled: !!(MODELS?.agy_installed || rd.agy), loading: GQUOTA_LOADING })}
		${run ? `<div class="section" id="run" data-id="${esc(run.id)}"><h2>${title}</h2>
			<p class="caption">${esc(run.mode_label)} · model ${esc(run.model)} · effort ${esc(effortName(run.effort))} · started ${when(run.created)}${run.attempts > 1 ? ` · continued ${run.attempts - 1}×, last ${when(run.started)}` : ''}${run.notes ? ` · note: ${esc(run.notes)}` : ''}</p>
			<div class="steps" id="d-stats">${stat('PubMed queries', pr.pubmed)}${stat('Crossref queries', pr.crossref)}${stat('Round', pr.rounds)}${stat('Records screened', pr.screened)}${stat('Unique works', pr.works)}${stat('Interferents', run.inventory.length || pr.interferents)}${stat('Evidence rows', pr.evidence)}</div>
			${completionBlock(run.completion)}
			${running ? `<pre class="live" id="live" data-keep="live">${esc(run.lines.join('\n\n')) || 'Starting…'}</pre>
				<div class="row-actions" style="margin-top:12px"><button class="btn danger" id="d-stop">Stop the search…</button><span class="caption">You can close the manager; the search goes on.</span></div>` : `
				${run.problem ? `<div class="note" style="margin-bottom:12px">${esc(run.problem)}</div>` : ''}
				${run.state !== 'done' ? `<div class="note" style="margin-bottom:12px">${run.state === 'stopped' ? 'This search was stopped before it finished.' : run.state === 'failed' && run.result?.text ? `The session ended with an error before the search was finished: ${esc(clipText(run.result.text, 300))}` : 'The session ended before the search was finished (see the session log; a plan limit is the usual reason).'} ${hasTable ? 'What it found so far is listed below and can be downloaded; it is not complete.' : ''} It can be continued from where it stopped.</div>` : ''}
				${hasTable ? `<div class="row-actions" style="margin:12px 0" id="d-files">
					<button class="btn primary" data-export="xlsx">Download Excel (XLSX)</button>
					<button class="btn" data-export="inventory_csv">Interference list (CSV)</button>
					<button class="btn" data-export="evidence_csv">Evidence table (CSV)</button>
					${run.report ? '<button class="btn" data-export="report">Report (Markdown)</button>' : ''}
					<span class="caption" id="d-msg">${int(run.inventory.length)} interferents · ${int(run.rows)} evidence rows · ${int(run.references)} references. Files are saved to Downloads.</span></div>` : ''}
				${gate(run.checks.coverage, 'Coverage check', 'passed', 'gaps remain')}${gate(run.checks.table, 'Table check', 'passed', 'errors found')}
				${table ? `<div style="margin-top:14px">${table}</div>` : ''}
				<details class="more" data-k="log" ${open.log ? 'open' : ''}><summary>Session log</summary><pre class="live short" id="live" data-keep="live">${esc(run.lines.join('\n\n')) || 'Nothing was written.'}</pre></details>
				<div class="row-actions" style="margin-top:14px">
					${run.state !== 'done' && !anyRunning ? `<button class="btn" data-cont="${esc(run.mode)}">Continue this search…</button>` : ''}
					${run.mode === 'quick' && !anyRunning ? '<button class="btn" data-cont="deep">Continue as deep search…</button>' : ''}
					<button class="btn" id="d-folder">Show working folder</button>
					<button class="btn danger" id="d-delete">Delete…</button>
					${run.result ? `<span class="caption" title="Counted against the limits of your Claude plan. Nothing is charged per session.">Uses your Claude plan · no extra charge</span>` : ''}
				</div>`}</div>` : ''}`;
	if ($('#live') && !liveBefore) $('#live').scrollTop = $('#live').scrollHeight;
	if (!sameRun) place.scrolls = place.scrolls.filter(([k]) => k === 'runs');
	restorePlace(place);
	const again = () => (view.name === 'discovery' ? discoveryView(true) : go({ name: 'discovery' }));
	if ($('#d-stop')) $('#d-stop').onclick = () => review({ op: 'discovery_stop', id: run.id }, { danger: true, confirmLabel: 'Stop', after: again });
	if ($('#d-delete')) $('#d-delete').onclick = () => review({ op: 'discovery_delete', id: run.id }, { danger: true, confirmLabel: 'Move to Trash', after: () => { view.id = null; again(); } });
	if ($('#d-folder')) $('#d-folder').onclick = () => api('/api/discovery/reveal', { id: run.id }).catch((e) => alertSheet('The folder could not be shown', e.message));
	for (const el of main.querySelectorAll('[data-export]')) {
		el.onclick = async () => {
			el.disabled = true;
			try {
				const r = await api('/api/discovery/export', { id: run.id, kind: el.dataset.export });
				$('#d-msg').textContent = `Saved to ${r.folder.split('/').pop()}: ${r.name}`;
			} catch (e) {
				alertSheet('The file could not be saved', e.message);
			}
			el.disabled = false;
		};
	}
	for (const el of main.querySelectorAll('[data-cont]')) el.onclick = () => review({ op: 'discovery', continue: run.id, mode: el.dataset.cont, model: $('#r-model')?.value || '', effort: $('#r-effort')?.value || '' }, { confirmLabel: 'Continue', after: () => { view.id = run.id; again(); } });
	if ($('#d-start')) $('#d-start').onclick = () => review({ op: 'discovery', analyte: $('#d-an').value.trim(), notes: $('#d-no').value.trim(), model: $('#r-model')?.value || '', effort: $('#r-effort')?.value || '', mode: main.querySelector('input[name=d-mode]:checked')?.value || '' }, { confirmLabel: 'Start', after: () => { view.id = null; again(); } });
	for (const el of main.querySelectorAll('[data-research]')) {
		el.onclick = () => {
			const name = el.dataset.research;
			go({ name: 'research', prefill: { analyte: run.analyte, interferent: name }, from: { id: run.id, analyte: run.analyte, interferent: name, name } });
		};
	}
	if ($('#research-several')) $('#research-several').onclick = () => researchSeveralSheet(run);
	for (const el of main.querySelectorAll('[data-run]')) el.onclick = () => { view.id = el.dataset.run; discoveryView(); main.scrollTop = 0; scrollTo(0, 0); };
	if (D.gemini_quota?.windows?.length && !GQUOTA?.windows?.length) GQUOTA = D.gemini_quota;
	bindModelField();
	bindUsageCard();
	if (isGeminiModel($('#r-model')?.value ?? run?.model) && (MODELS?.agy_installed || rd.agy) && !GQUOTA?.windows?.length && !GQUOTA_LOADING) refreshGeminiQuota(true);
	if (MODELS?.checking.running) pollModels();
	// while a search runs, the view follows it; an open sheet is never disturbed
	if (anyRunning) discoveryTimer = setTimeout(function tick() { if (view.name !== 'discovery') return; if (sheetEl.open) discoveryTimer = setTimeout(tick, 4000); else discoveryView(); }, 4000);
	else if (rd.signin?.running) discoveryTimer = setTimeout(function tick() { if (view.name !== 'discovery') return; if (sheetEl.open) discoveryTimer = setTimeout(tick, 3000); else discoveryView(); }, 3000);
}

/** Start searches for several interferents of a list; those there is no room for wait their turn. */
function researchSeveralSheet(run) {
	const marks = run.inventory.map((e) => researchMark(e, run.analyte, archive, D.researching));
	openSheet(`<h2>Research several interferents of ${esc(run.analyte)}</h2>
		<p class="caption">Each one becomes a search and an archive run of its own. As many as there is room for start at once, the others wait on the list in the Research section.</p>
		<div class="srows" style="max-height:34vh">${run.inventory.map((e, i) => `<label class="srow"><input type="checkbox" data-pick="${i}"><div><strong>${esc(e.interferent)}</strong> <span class="ctx">${esc(e.category)} · ${plural(e.sources, 'source')}${marks[i] ? ` · ${esc(marks[i].text)}` : ''}</span></div></label>`).join('')}</div>
		<div class="two"><div class="field"><label for="s-an">Analyte (English; also names the folders)</label><input id="s-an" value="${esc(run.analyte)}"></div>
			<div class="field"><label for="s-aps">Analytical performance specification</label><input id="s-aps" placeholder="%1"></div>
			<div class="field"><label for="s-model">Model</label><select id="s-model">${modelOptions('')}</select></div>
			<div class="field"><label for="s-effort">Effort</label><select id="s-effort">${effortOptions('')}</select></div></div>
		<div class="sheet-actions"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ok">Review…</button></div>`, true);
	$('#ok').onclick = () => {
		const interferents = [...sheetBody.querySelectorAll('[data-pick]')].filter((el) => el.checked).map((el) => run.inventory[Number(el.dataset.pick)].interferent);
		review({ op: 'research_many', interferents, analyte: $('#s-an').value.trim(), aps: $('#s-aps').value.trim(), model: $('#s-model').value, effort: $('#s-effort').value, from_discovery: { id: run.id } }, { confirmLabel: 'Start', after: () => go({ name: 'research' }) });
	};
}

/* ------------------------------------------------------------------ changes and settings */
function changesView() {
	const u = S.unpublished;
	const kept = S.backups || [];
	main.innerHTML = `<div class="head"><div><h1>Unpublished changes</h1><p class="muted">Saved on this Mac, not yet on GitHub or the website.</p></div>
		<div class="row-actions"><button class="btn" id="undo-last" ${u.commits.length ? '' : 'disabled'}>Undo the last…</button><button class="btn danger" id="discard" ${u.commits.length ? '' : 'disabled'}>Discard all…</button><button class="btn primary" id="pub" ${u.commits.length ? '' : 'disabled'}>Publish…</button></div></div>
		${u.commits.length ? `<div class="list">${u.commits.map((c) => `<div class="item"><div class="grow"><div class="t">${esc(c.subject)}</div><div class="s mono">${esc(c.sha)} · ${esc((c.date || '').replace('T', ' ').slice(0, 16))}</div></div></div>`).join('')}</div>
		<div class="section"><h2>Evidence tables affected</h2>${u.tables.length ? `<div class="list">${u.tables.map((t) => `<div class="item"><div class="grow"><div class="t mono">${esc(t.file)}</div><div class="s">${esc(t.analyte)}</div></div><span class="chip ${t.kind === 'deleted' ? 'warn' : 'new'}">${t.kind}</span><span class="num muted">this Mac ${int(t.local_rows)} · GitHub ${int(t.github_rows)}</span></div>`).join('')}</div>` : `<div class="empty">No evidence table differs; only other files changed.</div>`}</div>`
		: `<div class="empty">Nothing is waiting. This Mac and GitHub hold the same data.</div>`}
		${kept.length ? `<div class="section" id="kept"><h2>Undone or discarded, still kept on this Mac</h2><div class="list">${kept.map((b) => `<div class="item"><div class="grow"><div class="t">${esc(b.commits[0].split('  ').slice(1).join('  '))}${b.commits.length > 1 ? ` <span class="muted" style="font-weight:400">and ${plural(b.commits.length - 1, 'more change')}</span>` : ''}</div><div class="s">removed ${esc(b.at)}${b.fits ? '' : ' · the database went on since, so it cannot be put back on top'}</div></div>${b.fits ? `<button class="btn" data-restore="${esc(b.ref)}">Bring back…</button>` : ''}</div>`).join('')}</div></div>` : ''}`;
	$('#pub').onclick = publish;
	$('#undo-last').onclick = () => review({ op: 'undo_last' }, { danger: true, confirmLabel: 'Undo this change' });
	$('#discard').onclick = () => review({ op: 'discard' }, { danger: true, confirmLabel: 'Discard changes' });
	for (const el of main.querySelectorAll('[data-restore]')) el.onclick = () => review({ op: 'restore_backup', ref: el.dataset.restore }, { confirmLabel: 'Bring back' });
}

function settingsView() {
	main.innerHTML = `<div class="head"><div><h1>Settings</h1></div></div>
		<div class="card" style="display:grid;gap:14px;max-width:720px">
			<div class="field"><label for="arch">Literature archive folder</label><input id="arch" value="${esc(S.archive)}"></div>
			<div class="row-actions"><button class="btn primary" id="savecfg">Save</button><span class="caption" id="cfgmsg"></span></div>
			<p class="caption" style="margin:0">Database on this Mac: <span class="mono">${esc(S.repo)}</span><br>The archive is only read. Full-text PDFs are never copied into the database.</p>
		</div>`;
	$('#savecfg').onclick = async () => {
		try {
			await api('/api/config', { archive: $('#arch').value });
			$('#cfgmsg').textContent = 'Saved.';
			refresh();
		} catch (e) {
			$('#cfgmsg').textContent = e.message;
		}
	};
}

/* ------------------------------------------------------------------ self-test (Manager --selftest) */
window.__errors = [];
addEventListener('error', (e) => window.__errors.push(e.message));
addEventListener('unhandledrejection', (e) => window.__errors.push(String(e.reason?.message || e.reason)));
/** Opens every section, one analyte, one table and the screening of that table; changes nothing. */
window.__selftest = async () => {
	const wait = async (test, ms = 90000) => { const t = Date.now(); while (!test() && Date.now() - t < ms) await new Promise((r) => setTimeout(r, 200)); return test(); };
	const seen = [];
	await wait(() => S && db && archive);
	for (const name of ['overview', 'research', 'discovery', 'archive', 'database', 'changes', 'settings', 'screening']) {
		go({ name });
		const ok = await wait(() => $('h1', main) && (name !== 'screening' || (!!screenAll && !!$('#rescan'))) && (name !== 'research' || $('h1', main).textContent === 'Research') && (name !== 'discovery' || $('h1', main).textContent === 'Literature screening'));
		seen.push(`${name}=${ok ? $('h1', main).textContent : 'FAILED'}`);
	}
	if (db?.length) {
		go({ name: 'analyte', root: 'database', analyte: db[0].folder });
		seen.push(`analyte=${$('h1', main)?.textContent}`);
		await openTable(db[0].folder, db[0].tables[0].file);
		seen.push(`table=${main.querySelectorAll('table.grid tbody tr').length} rows shown`);
		let shown = false;
		screenSheet({ kind: 'table', analyte: db[0].folder, file: db[0].tables[0].file }, () => {});
		shown = await wait(() => !!$('#ok', sheetBody) || /could not/.test(sheetBody.textContent), 30000);
		seen.push(`screen sheet=${shown ? 'shown' : 'FAILED'}`);
		closeSheet();
	}
	await refresh(true);
	await wait(() => !CHECKING, 30000);
	seen.push(`rescan=${S ? 'ok' : 'FAILED'}`);
	go({ name: 'overview' });
	return JSON.stringify({ seen, errors: window.__errors, places: [S.local.rows, S.github.rows, S.website.rows] });
};

refresh(true);
setInterval(() => !sheetEl.open && refresh(), 60000);
