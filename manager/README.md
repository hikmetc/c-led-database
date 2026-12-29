# Database manager

A small desktop app for the maintainer. It shows what the database holds in its three places and
lets you change it, always after a review:

- **This Mac** - the repository folder (the working copy; every change is a local commit).
- **GitHub** - `origin/main`.
- **Website** - what the deployed site currently shows.

## What it does

| Section | What you can do |
|---|---|
| Overview | Row, analyte and table counts in the three places, whether they agree, the state of the last website build |
| Research | Start a literature search and extraction for an analyte, an interferent and an APS, follow it, stop it, continue an unfinished run, continue it at once, put searches on a waiting list, try missing full texts again, repeat a past search and add only its new rows |
| Literature screening | Give only an analyte: find everything reported to interfere with its measurement, as a fast or a deep search of PubMed and Crossref; follow, stop, continue; download the interference list as CSV and XLSX; start research for several interferents of the list at once |
| New from archive | Every run of the literature archive with its status: not in the database, newer than the database, in the database, searched without finding evidence, cannot be imported or read. Find, filter and sort; import or update a run, or import several in one step |
| Database | Browse and search analytes, tables and rows; go to a row by its id. Change values, delete rows, add a row, delete a table. Edit an analyte (name, system, unit, kind of property, APS, synonyms), delete an analyte, rename an interference cause or move it to another concept |
| Screening | Check the whole database, one table, or a run before import against the rejection criteria; see why each row fails; reject after confirmation. Ask Crossref whether an article of the database was retracted. Read the rows in which the build found two statements that disagree, and open each in its table |
| Unpublished changes | What is saved on this Mac but not on GitHub. Publish, undo the last one, discard all, or bring back what was undone or discarded |
| Settings | The archive folder |

## How a change happens

1. You ask for a change. Nothing is touched yet.
2. The app shows a **plan**: exactly what will change, the warnings (for example row ids that
   shift when rows are deleted), and where it takes effect. You confirm or cancel.
3. On confirmation the change is made as a transaction: edit, rebuild, validate, audit, then a
   **local commit** (the local backup). If any step fails, every file is restored.
4. GitHub and the website change only when you choose **Publish**, which is planned and confirmed
   the same way. Publishing pushes to GitHub; GitHub then rebuilds the data and the website and
   runs the tests. The app follows that build in the background and shows it in the Overview;
   you can go on working meanwhile.

"Back" in a plan returns to the form or the screening as you left it, and so does an error.

**Changes in a table that are not saved yet** are kept in the manager's settings folder
(`drafts.json`). Leaving the table or quitting the app does not lose them: the Overview names them
and opening the table brings them back. If the table was changed in the meantime they no longer fit
its rows; they are dropped and the app says so.

Importing uses `scripts/import_archive.py`, so the same rules apply as on the command line.

## When an operation goes wrong half-way

- **A failure before the commit** (the build does not pass, the commit itself fails): every
  tracked file is put back to the last commit, staged or not, and files the operation added are
  removed. The log says "Restored. Nothing was changed." only after checking that this is true;
  otherwise it names the files that still differ.
- **A file changed between the plan and your confirmation** (another program, a session editing
  the code): the operation stops before it touches anything, and that file is neither committed
  nor deleted. An operation commits and undoes only its own files; a file that something else
  changes while the build runs stops it and is left as it is.
- **You quit the app while an operation runs:** the back end finishes the operation (or its
  rollback) first and then ends by itself. The window closes at once; the work is not cut off.
- **The back end is killed, or the Mac loses power:** a journal
  (`~/Library/Application Support/EFLM-LED-Manager/journal-<repository>.json`) records which operation was
  running. At the next start the Overview names it and the files it left, and offers
  "Restore…", which puts them back to the last commit after you confirm. Until then nothing else
  can be changed.

## The default APS of an analyte

"Edit analyte" sets the default APS as a percentage or as an absolute value. An absolute APS
needs a value; its unit is the analyte's reporting unit, the first recognised unit named in the
analyte's Unit text (pH, %, mmHg, kPa, mmol/L, nmol/L, ng/mL, ng/L, INR or s). The registry record
then carries `aps_absolute` and `aps_absolute_unit` beside `aps_percent`, which is kept for
readers who switch back to a percentage on the website. Absolute changes reported in another unit
of the same kind are converted to the reporting unit (kPa and mmHg, ng/mL and ng/L, and nmol/L
where the record gives `molar_mass`); a row that cannot be brought there is not judged. Criterion 17 of the screening (recorded
verdict against the percent change) is not applied to such an analyte.

## Publishing and discarding

- **Publish** works from the branch `main` only. Before anything is sent the data layer is
  rebuilt and validated once more; a failing build stops the publish. The plan says when the
  unpublished changes hold more than data (the manager program, the build scripts, the website):
  they are sent together, the app cannot split them.
- **Undo the last** takes back the newest unpublished change only, **Discard all** every one of
  them. Both first keep a backup reference (`refs/manager-backup/<time>`). "Undone or discarded,
  still kept on this Mac" lists them; **Bring back** restores one as long as the database has not
  moved on since. The plan says when the list holds program changes as well as data.
- A plan belongs to the commit it was made on. If the repository moved to another commit before
  you confirm, the operation is refused and has to be reviewed again.
- Only one manager works on a repository at a time (`.git/manager.lock`).
- A session is recognised by its process id together with its start time, so a number reused
  by another program is never taken for a running session, and Stop never signals such a
  program. Stop waits until the session has ended and forces it when it does not.

## Research

The research itself is not done by the manager. It is done by Claude Code with the maintainer's
own pipeline skill (`laboratory-interference-pipeline-v2`, or `laboratory-interference-pipeline`
where the newer one is not installed): PubMed and Crossref search and screening,
full-text download through Firefox with the Full-Text Fetcher extension, PDF-to-Markdown
conversion, extraction of the 29-column table, and the report, all written into the literature
archive. The manager starts that session unattended, shows what it is doing, and can stop it.

What it needs, and checks before it starts:

- Claude Code, as shipped with the Claude desktop app, signed in to your account;
- the archive tool in the archive folder (`_system/tools/literature_archive.py`);
- Firefox open, signed in with institutional access, with the extension watching the queue
  (you do this yourself; the manager only reports whether Firefox has answered recently);
- the PDF to Markdown converter (optional: without it the PDFs are read directly).

What the unattended session is allowed to use: reading and writing files, the two search
servers (and no other MCP server: `--strict-mcp-config`), and a list of shell commands (`python3`,
`sleep`, `ls`, `cat`, `head`, `tail`, `grep`, `wc`, `find`, `mkdir`, `cp`, `date`, `echo`,
`pdftotext`, `pdftoppm`, `pdfinfo`). The list of tools is not what confines the session: `python3` can run any code. What confines it is
Claude Code's own sandbox, which the manager switches on for every session it starts
(`--settings`, on macOS the system's Seatbelt): shell commands can write only into the folder of the session's own run and its own scratch folder and have no network
access. The file-editing tools are allowed for those two only (`Edit(//<run folder>/**)`; a bare
"Write" would let them write anywhere). The archive's `_system` folder and the Full-Text
Fetcher's settings are closed to both, so the session cannot change the one program that runs
outside the sandbox: the archive tool (`_system/tools/literature_archive.py`), which moves
downloaded files and starts the PDF converter. The session does not call that tool itself but
the manager's guard (`manager/archive_guard.py`), and only the guard is exempt, when called
alone: it fixes the archive and the run, refuses a second `--archive`, another run and the `init-run` and `migrate` commands, and passes
a path argument (`--run-dir`, `--json-file`, `--input`, `--csv`, `--summary-file`) on only when
it lies inside that run or the temporary folder, so the tool cannot be used to copy another
file of this Mac into the archive. The session can read files elsewhere on the Mac, except the
usual places of keys, tokens and browser sign-ins (`~/.ssh`, `~/.aws`, the browsers' profile
folders and similar; the list is `SECRET_PLACES` in `manager/discovery.py`, and a secret kept
elsewhere is not covered) and the search servers' settings; its only way to the network is the
PubMed and Crossref tools. It can read the other runs of the archive but not write into them; within
its own run it is told never to overwrite a file, but nothing enforces that. To switch the sandbox off (for example if a step of your pipeline needs
something it blocks), set `"sandbox": false` in
`~/Library/Application Support/EFLM-LED-Manager/config.json`; the plan then says so. The session
never touches the database:
a finished run appears under "New from archive" and goes through screening and import there.

A **Gemini** session (Research or Literature screening) is confined differently, because its
program allows less. Antigravity CLI (`agy`) has a terminal sandbox, but on a personal Google
account a command it blocks is simply run again outside it ("BypassSandbox"), and an unattended
session approves that by itself; tested with agy 1.6.1. The manager therefore starts the whole
session inside the macOS sandbox itself (`sandbox-exec`, the same Seatbelt that Claude Code uses;
`seatbelt_profile` in `manager/discovery.py`), with `--no-server` so that its tools run in that
process and not in a shared server started elsewhere. The CLI, its file tools, every command it
runs and the search servers it starts can write only into its own run and the archive's queue and index (Research) or the
search's own folder (Literature screening), the temporary folder, the Full-Text Fetcher's log
folder (Research) and the CLI's own state folder (`~/.gemini/antigravity-cli`, without its
settings and programs). The archive tool's code (`_system/tools`), the server list the manager
writes for the session (`.agents`) and the skill's folder are closed to it, and so are the places
of keys, tokens and browser sign-ins (the keychain excepted: the CLI keeps its Google sign-in
there). Inside that sandbox the archive tool runs as well, through the same guard; it needs
nothing outside it, because the PDF converter is started by the Firefox side, not by the session.
Two differences from a Claude session remain: the session approves its own actions, and its
commands are not cut off from the network (the model is reached over it); Antigravity's own web
tools are switched off (`read_url`, `execute_url`). Gemini sessions never use an API key: the
manager removes `GEMINI_API_KEY`, `GOOGLE_API_KEY` and the Vertex and Code Assist switches from
their environment, and Gemini CLI counts as ready only when it is signed in with Google. The
Gemini models offered are read from `agy models`, so the list follows Antigravity's updates; the
older models only Gemini CLI runs are listed after them.

The model is chosen in the form. The list is not fixed: it is read from the installed Claude
Code program, which names every model it knows, so it follows the Claude desktop app's updates.
"Check which models work" asks each model for a one-word answer through your account and marks
the ones that do not answer; those cannot be chosen.

The effort is chosen next to the model, in the Research form and in the Literature screening
form alike: the default of your Claude Code settings, or low, medium, high, extra high or
maximum. It is passed to Claude Code as its `--effort` option. A higher level reasons more at
each step, takes longer and uses more of your plan. The plan you confirm names both the model
and the effort, and the session line shows them afterwards.

The session uses your Claude account and its usage. It keeps running if you close the manager,
and is shown again when you come back. Its log is kept under
`~/Library/Application Support/EFLM-LED-Manager/research/`.

### Waiting list

When as many sessions run as are allowed, or when several interferents are started from a
literature screening list, the searches there is no room for wait in order. The next one starts by
itself when a session ends, as long as the manager is open, the plan has usage left and nobody
stopped it. "Remove" takes one off the list. A search that cannot start says why and is tried again.

### How broad a search is

The sessions search with the manager's own PubMed and Crossref server (`manager/search_server.py`,
called `led-pubmed` and `led-crossref` in a session; no key and no setup). It reads a PubMed result to its end, 200 records per call, pages through
Crossref, fetches up to 50 abstracts together, and follows an article to similar articles, its
references and the articles that cite it. A record a session has seen is counted but not listed
again, which keeps overlapping searches cheap.

Every search is written down as it is made in the run's `01_screening/searches.jsonl`, and every
record found, once, in `found_records.csv`. From these, and not from what the session says it did,
`manager/search_check.py` decides whether the search is complete: at least 7 PubMed queries read to
their end, at least 8 Crossref queries with 100 records each (one limited to old works, one to
recent ones), similar articles and references followed for every shortlisted article, and a line in
the screening log for every record. Until then the guard refuses to close the screening or to queue
the downloads, and tells the session what is missing. A PubMed query with more than 1,000 records may
stay unread when the session names the narrower queries that took its place. A session that cannot
finish, for example because a database is down, leaves the screening open and the manager continues
the run. Runs whose screening was closed before this check existed are left as they are; "Search
again" searches them anew.

### Several searches at the same time

Up to ten research sessions can run side by side; the form stays open while others run. What keeps
them apart is enforced, not only asked for:

- **One run, one session.** The manager opens the run folder itself before the session starts
  (`init-run`) and ties the session to it. The sandbox and the guard let a session write into that
  run only. A second session on the same run, or on the same analyte and interferent, is refused.
- **Nothing shared.** Each session has its own copy of the skills, server list and scratch folder
  (`research/work/<session>/`, `/private/tmp/eflm-led-...`), its own record (`research/sessions/`)
  and log.
- **One pace for searching.** The search servers of all sessions take turns (`manager/search_gate.py`)
  and ask again after a pause when a database refuses a request or does not answer, so a failure is
  not taken for "nothing found".
- **One download at a time.** Firefox takes the runs one after the other: first the first round of
  each, then the retry rounds. A session whose request still waits after 30 minutes ends; the
  manager continues the run when its full texts are there.

Several sessions need version 3.3.0 or newer of the archive tool and of Full-Text Fetcher's helper,
which lock the files that runs share (index, queue, caches). With an older one the manager runs one
session at a time and says so. `"max_sessions"` in `config.json` lowers the limit. The sessions share
your plan: ten use it about ten times as fast, and a usage limit stops them all; Continue takes each
up again. More than ten would not finish more searches: Firefox fetches for one run after the other, and
one 5-hour window of the plan held about 16 searches (Opus 5.6, medium effort, 25 December 2026). While sessions run or full texts are fetched, the manager keeps the Mac from going to sleep by
itself (`"keep_awake": false` switches that off); closing the lid still stops everything until it is
opened.

### A run is continued until it is complete

A session ends when Claude Code ends: after its report, after a lost connection, or while
Firefox is still fetching full texts that failed at first. The run is then often not over. While
the manager is open it looks at every ended session in the list every 45 seconds and acts by itself
(`manager/autocontinue.py`):

- while full texts are still being fetched, or the PDF converter works, it **waits without a
  session** (waiting costs no usage), and says so under the session;
- when the download is over and full texts arrived after the last table or report was written,
  or the extraction or the report is not finished, it **starts a session that continues the
  run**: the new PDFs are read, their rows are added as a new version of the table, the report
  is brought up to date;
- when a session ended with an error it waits for the internet connection, then continues;
- it starts at most five sessions of its own for one run, never continues a session you stopped,
  and does not start again after a usage limit or an expired sign-in (that needs you).

"Do not continue by itself" under the session switches this off for the run; `"auto_continue":
false` in `config.json` switches it off altogether. The manager has to be open for this: a
session goes on when the manager is closed, but nothing continues the run until it is opened
again. A download with no sign of life for 45 minutes (Firefox closed) is taken as over.

The sessions use your Claude sign-in and count against the limits of your plan; no key of the
API is used and nothing is charged per session.


### Trying missing full texts again

"Try the N missing full texts again…" under a session, and "Fetch missing…" in the list "Past
searches", put only the articles that did not arrive back into the download queue
(the archive tool's own `retry` command). The literature is not searched again and nothing is
overwritten. When the download is over and new full texts are there, the manager starts one session
that adds their rows as a new version of the table and updates the report; when nothing new came, it
says so and starts none. The request is kept in `research/refetch.json`, so it survives closing the
manager. Full texts you open yourself from the add-on's "Waiting for you" list are read together,
once no further one has come for five minutes.

### Searching again, and adding only what is new

"Past searches" under Research lists every earlier search. "Search again…" plans the same analyte,
interferent and APS as a new run with its own folder. The session is told which articles the database
already has for this cause (they are not read or extracted again) and to split queries that PubMed
cuts off at 100 records.

"Add new rows…" (Past searches, New from archive) compares a run with the database **by article**
(DOI, PubMed ID, reference; `manager/newrows.py`), because a second extraction words the same result
differently. New articles are ticked; articles the database has for this cause are left out; an
article with the same year and title but no matching identifier is pointed out and left to you; rows
that were rejected or taken out earlier do not come back by themselves. The rows you take are screened
and added (`import_archive.py --add-only`): no row in the database is changed or removed, and row ids
stay. "Replace table…" is the old "Update…": it puts the run's table in place of the one that is there.
What was added is noted in `taken.json`, so the run is no longer listed as waiting until it gets a
newer table.

"Continue now" under the last session starts what the manager would otherwise start by itself later.

### Signing in to Claude

The sessions use the Claude sign-in of this Mac, which ends from time to time. Research and
Literature screening check it at the top of the section ("Claude Code is signed in") and do not
start a session without it. When it has ended, **Sign in…** there starts Claude Code's own
sign-in (`claude auth login --claudeai`, the Claude subscription, never API billing): the
sign-in page opens in your browser, you finish it there, and the section shows the result by
itself. The manager never sees a password, a code or a token. A run whose session stopped at the
sign-in is continued by itself once you are signed in again (a search that stopped before it
made its run folder is started again with the same names and APS).

## Literature screening

The page is laid out from top to bottom as: the form for a new search, the list of earlier
searches, and under them the search you opened (the latest one when you have not chosen).
While a search runs, the form is replaced by a line saying so.

This section answers a different question from Research: not "how large is the effect of X on
Y?" but "what are all the X's?". You give only an analyte. Claude Code runs the maintainer's own
skill `laboratory-interference-discovery`, which searches PubMed and Crossref through the
manager's own PubMed and Crossref server and writes an inventory in which every
interference is backed by its sources, each with full citation, PMID and DOI. The manager starts
that session unattended, shows its progress, and turns the result into files (`manager/discovery.py`).

Two kinds of search, as the skill defines them; one has to be chosen, neither is taken silently:

- **Fast search** (the skill's "quick" mode): the open sweep and the core categories in both
  databases and one confirming round. Roughly 15 to 30 minutes. Not every category is searched
  and saturation is not checked.
- **Deep search**: every category of the skill's taxonomy in both databases, then a dedicated
  search for each interferent found, repeated until a round finds nothing new. One to two hours
  or more for a well-studied analyte, and a large share of the plan's usage.

A fast search can be continued as a deep search, and a search that was stopped or that ended
early (for example at a plan limit) can be continued; the session then loads the working files
and does not repeat the queries already in its log.

While a search runs the section shows the number of PubMed and Crossref queries, the round, the
records screened, the unique works, the interferents and the evidence rows, read from the
session's working files, and the session's messages. When it has a table, the interference list
is shown by category and the skill's own two gates are run on the result and shown: the coverage
check (was the search complete for its mode?) and the table check (is every row well formed and
tied to a record that was actually retrieved?).

Downloads, saved to the Downloads folder and shown in the Finder; an existing file is never
overwritten:

| File | Content |
|---|---|
| Excel (XLSX) | Sheets: Interference list, Evidence, References (with DOI links), Search log, About |
| Interference list (CSV) | One line per interferent: category, testing phase, directions, methods, number of sources, citations, PMIDs, DOIs |
| Evidence table (CSV) | The skill's 14-column table, one line per interferent and source |
| Report (Markdown) | The skill's report with coverage note, tables, references and limitations |

What it needs, and checks before it starts: Claude Code, the two search servers, and the skill
(looked for in `~/.claude/skills/` and in the folders where the Claude desktop app unpacks
skills). The skill itself is not part of this repository. The session may read and write files,
use the two search servers and run `python3`, `sleep`, `ls`, `cat`, `head`, `tail`, `grep`, `wc`,
`find`, `mkdir`, `cp`, `date`, `echo`, and no MCP server other than the two search servers. As in
Research, the session's shell commands run in the sandbox: they write only into the search's own
folder and have no network. There is no full-text tool, so what the skill asks of one is left out
and named in the report.

Each search has its own folder under
`~/Library/Application Support/EFLM-LED-Manager/discovery/`; deleting a search moves that folder
to the Trash. Nothing in this section touches the database, the archive, GitHub or the website.
The result is a list of what the literature reports, with its sources; no literature search can
prove that nothing was missed.

### From the list to Research

The interference list is a starting point, not database evidence, and it never enters the
repository: it is not imported, not committed and not published. The way into the database is
the Research section, one interferent at a time.

- Every line of the list has a **Research...** button. It opens the Research form with the analyte
  and the interferent filled in; you check the two names (they also name the archive folder), give
  the analytical performance specification and confirm as usual. Research works on one
  interferent at a time, so the button says so while a session is running.
- The list shows what became of each interferent: research started (with the time), research
  unfinished, in the archive but not imported, in the database. A run is matched on its names:
  the interferent has to be the same, the analyte the same once a qualifier in brackets is left out
  ("oxygen saturation (blood)" and "Oxygen saturation"). A research started from the list is
  found by the names it was given, even if you changed them in the form. A run you named
  differently by hand is not recognised.

## Plan usage and completion

Both search sections (Research and Literature screening) show two things about a session.

**Plan usage.** While it works, Claude Code reports how full the account's usage windows are
(the 5-hour window and the 7-day window) and when each resets. The manager shows the last report
as two bars with the time of the report. It is updated only while a session runs: between
sessions nothing newer can be known, so an older figure is shown with its age, and a window whose
reset time has passed is shown as reset. The last report is kept in
`~/Library/Application Support/EFLM-LED-Manager/quota.json`.

**Completion.** A count of the steps that are finished, not a forecast of the time left.

- Literature screening: categories searched in both databases (the categories the chosen kind of
  search requires, read from the skill), then for a deep search the interferents that have their
  own search in both databases, for a fast search the confirming round; then the evidence table,
  the skill's two checks and the report. In a deep search every newly found interferent adds a
  step, so the percentage can go down for a while.
- Research: the five stages of the pipeline (literature search, full texts, PDF to text,
  extraction, report); the full-text stage counts by downloaded files.

## Inclusion screening

Before a run is imported, and on demand for any table, every row is checked against the
rejection criteria of `scripts/screening.py`:

| # | Criterion | Decided |
|---|---|---|
| 1 | Not enough information to find the source: no DOI, no PubMed ID, no full reference, and a citation without an author and a year | automatically |
| 2 | No citation | automatically |
| 3 | No value in any of the 11 data fields | automatically |
| 4 | The source did not measure this analyte | by hand |
| 5 | The cited file is not the article | by hand |
| 6 | The table does not have the 29 columns | at import (whole table) |
| 7 | A row reaches no canonical interference cause | by the build |
| 8 | Duplicate of another row: same source, platform, analyzer, concentrations and values | automatically |
| 9 | The DOI is malformed, or doi.org does not know it (optional online check) | automatically |
| 10 | Out of scope: not analytical interference or pre-analytical error. A true change of the level in the patient (a drug effect, a disease, a physiological change) that was measured correctly is no error; an infused fluid or electrolyte that changes the result is one | automatically when the row itself says so, otherwise pointed out or decided by hand |
| 11 | A comparator or control arm written as the interferent, with an up or down direction | pointed out, decided by hand |
| 12 | The same measurement under another cause: same source, baseline, final value and percent change in another table of the analyte | pointed out, decided by hand |
| 13 | The identifiers of the source disagree: one PMID with two DOIs, or a citation naming an author who is not in the full reference | pointed out, decided by hand |
| 14 | The sign of the percent change contradicts the direction of effect | pointed out, decided by hand |
| 15 | Calculated and reported percent change differ in sign or clearly in size | pointed out, decided by hand |
| 16 | The article has been retracted according to Crossref (optional online check) | automatically |
| 17 | The recorded APS verdict contradicts the numeric change (a change exactly equal to the APS is not a contradiction; a sentence that states the study's own call, or says the APS cannot be applied, is not judged) | automatically |
| 18 | The value was taken over from another publication (a secondary citation) | pointed out, decided by hand |
| 19 | The value is a simulation or a calculation, not a measurement | pointed out, decided by hand |
| 21 | Animal study: the specimen came from an animal, not from a human | automatically |
| 22 | The specimen is not the one the analyte is defined for (its system): venous blood for an analyte defined in arterial blood, plasma for one defined in serum | automatically |

Criterion 10 in two examples: cortisol was given and the cortisol is high, or insulin lowered the glucose:
the level truly changed, nothing was measured wrongly, and the row is out of scope. In scope are effects
shown in vitro, additives such as K-EDTA, infused fluids and electrolytes that raise or lower a result,
a drug or metabolite in the blood that disturbs the assay, and errors of collection or handling. The sessions get the same rule
(`SCOPE_RULE` in `skill_rules.py`). When a whole run is about true changes, "Import nothing" in its
screening sheet takes it off the list of waiting runs; its files stay in the archive.

Criteria 11 to 15, 18 and 19 never reject a row by themselves: the screening finds the rows and
says what it found, and you choose "Keep" or a reason for each. Ticking the online check asks
doi.org whether each DOI exists (criterion 9) and Crossref whether the article was retracted
(criterion 16); only the DOIs are sent.

The same criteria can be applied before a table is imported, with no change to anything:

```bash
python3 scripts/screen_table.py <extraction table.csv> --analyte "<analyte>"
```

The three literature skills (pipeline, screening, extraction) belong to your Claude account;
Claude Code downloads them and never uploads a change, so they cannot be edited from this Mac
in a way that lasts. For the sessions it starts, the manager therefore makes its own copy of
each skill at every start, from the copy that is current on this Mac, and adds the inclusion
rules of the database at the end where the text does not hold them yet
(`manager/skill_rules.py`); the copies live under
`~/Library/Application Support/EFLM-LED-Manager/research/work/<session>/skills/`. Your account's skills are not
changed.

Two sets of the three skills are known, and the newest one that is complete on this Mac is used:
`laboratory-interference-pipeline-v2` with `laboratory-interference-screening-combined-v3` and
`laboratory-interference-pdf-extraction-v3` (these carry the inclusion rules in the account
itself), otherwise `laboratory-interference-pipeline` with
`laboratory-interference-screening-combined-v2` and `laboratory-interference-pdf-extraction-v2`.
The sets are never mixed, because a pipeline calls the other two skills by name. Run
`python3 manager/skill_rules.py` to write the set in use, with the rules, into
"EFLM skills with inclusion rules" on your Desktop.

A Research session started from the manager is told the inclusion rules of the database (human
specimens only, the analyte's specimen, one measurement under one cause, no comparator arm as
a row, how the absolute change and the verdict are written) and to run this pre-check after
its extraction, correct from the source what it lists, and put the result into its report.

The screening sheet lists every rejected row with the criterion and the concrete reason (for
example which row it duplicates, or the two numbers that disagree). You can untick a row to keep
it, and for the criteria that only a person can judge the app lists the rows worth looking at
and you choose the reason. Nothing is rejected until you confirm the plan. Rows that pass go
into the database folder; every rejected row is written in full, with its criteria, reason, date
and whether it was decided automatically or by hand, to `meta/rejected_rows.csv`.

Criterion 21 looks only at the sample type, and only rejects when that text itself says the
specimen is animal ("rat serum", "equine arterial blood", "plasma from 20 dogs"). An animal word
alone is not enough: reagents and interferents are often of animal origin (rabbit thromboplastin,
bovine albumin, porcine heparin, ovine Fab), and a sample type that names humans is never
rejected automatically.

Criterion 22 compares the sample type with the analyte's **system** in the registry. The system
is the rule: an analyte defined as "Blood (arterial)" rejects venous and capillary results, one
defined as "Serum" rejects plasma and whole blood, one defined as "Serum or plasma" accepts both.
To accept another specimen for an analyte, change its system (Database, Edit analyte). A sample
type that does not say which vessel or matrix it is, is not a mismatch. Where the interferent is
itself about the specimen (wrong sample type, plasma in place of serum, a body fluid in place of
blood), the row is pointed out for you to decide and is not rejected automatically.

Criterion 17 needs judgement for an analyte whose APS is read as an absolute difference in some
sources (the screening shows the analyte's APS note in that case).

## Importing several runs, and cells that cannot be read

"Import several…" lists the finished runs that need no decision beyond a name: their analyte is in
the database, the cause has no evidence yet, every cell can be read, and the table was not deleted
from the database before. Rows that fail an automatic criterion are left out and archived with
their reasons. The runs you tick are written together, checked by one build and saved as one
commit; if one of them fails, none is imported.

A table is refused when a row has too many or too few cells, when a direction or an appraisal is
not one of the known words, or when a percentage can be read in two ways ("14,100 %"). The import
form names each such cell and asks what it should be. The correction goes into the database; the
archive's own table is not changed.

## Notifications

The app asks macOS for permission to notify you when a search has ended or needs you, and shows the
number of sessions that need you on its Dock icon. If the program files changed while the app was
open (after a pull or a commit), it says so and offers to restart; research sessions go on.

## Limits

- An analyte's folder name and id prefix, and a cause's key, cannot be changed: every row id and
  every website address depends on them.
- A published change cannot be withdrawn from the app, only corrected by another one. It stays in the public git history.
- The app works on the repository folder it was built for. The archive is only read.
  Full-text PDFs are never copied.

## Build and run

```bash
manager/build_app.sh            # builds ~/Applications/EFLM Database Manager.app
```

Needs the Xcode command line tools (`swiftc`) and the project's Python environment (`.venv` with
`pip install -r requirements.txt`). Run the script again if the repository folder is moved.
If the back end stops while the app is open, the app starts it again and reloads by itself.

## Tests

```bash
manager/tests/run.sh                                   # every operation, in a throwaway clone
"$HOME/Applications/EFLM Database Manager.app/Contents/MacOS/Manager" --selftest          # the built app
"$HOME/Applications/EFLM Database Manager.app/Contents/MacOS/Manager" --selftest-restart  # recovery
```

`run.sh` clones the repository with its own origin, archive and settings, drives the interface
through every operation (edit, delete, add, screen, reject, import of a new cause and of a new
analyte, analyte and cause changes, table and analyte deletion, publish, update, discard, research and
literature screening with a stand-in for Claude Code and for the skill) and
checks the repository after each step; a second pass forces the build to fail and checks that
everything is undone; a third part (`test_recovery.py`, over HTTP) checks a commit that fails
after staging, a change between plan and confirmation, a killed back end with the restore that
follows, and quitting during an operation. The parts run at the same time, each in a clone of its
own; `run.sh "unit lists"` runs only those named. `--selftest` opens every section of the built app in its real window and
changes nothing; `--selftest-restart` also stops the back end on purpose and expects the app to
recover. Set `PW_CHANNEL=chrome` to use an installed Chrome.

Without building the app, the same interface runs in a browser:

```bash
.venv/bin/python manager/server.py     # prints the address to open
```

## Parts

- `server.py` - the local back end: Python standard library only, bound to 127.0.0.1, every
  request needs the session token. It plans, applies and publishes changes.
- `discovery.py` - literature screening: starts and follows the discovery session, builds the
  interference list and writes the CSV and XLSX files (standard library only).
- `ui/` - the interface: plain HTML, CSS and JavaScript, no dependencies, no network.
- `macos/Main.swift` - a native window (WKWebView) that starts the back end and stops it on quit.
