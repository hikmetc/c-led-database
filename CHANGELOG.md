# Changelog

## Unreleased

Three new analytes, lactate, oxygen saturation and lithium, and a website that shows how strong the
evidence behind each number is. The database holds 12,857 evidence rows of 11 analytes in 179 tables;
release 0.4.1 held 11,949 rows of 8 analytes in 117 tables, of which 411 have been removed since. Rows
rejected by the inclusion criteria are kept, with the reason, in `meta/rejected_rows.csv`.

### Changed
- Scope: a true change of the level in the patient that was measured correctly is no error of the
  measurement, and is out of scope however large it is (criterion 10): a drug that lowers or raises
  the level (insulin and glucose), a diet, a disease or a physiological effect. In scope are effects
  shown in vitro, tube additives, infused fluids and electrolytes that change the result, substances in
  the blood that disturb the assay, and errors of collection or handling. By this rule 47 rows were
  removed: ethanol on lactate (12), hawthorn on digoxin (9), body
  temperature (17) and native lipids (1) on INR, anesthesia with nitrous oxide on
  pO2 (6), and ethylene glycol on pH (2), whose table held no other row and is gone. They are kept,
  with the reason, in `meta/rejected_rows.csv`.
- Importer: criterion 10 is applied automatically where the row's own text says that the level truly
  changed; a row that may be such a case is pointed out.
- Sessions: the scope rule is part of the instructions of every research session and literature
  screening, and of the manager's copy of the skills, also where the account's skills hold the
  older rules already (`SCOPE_RULE` in `manager/skill_rules.py`).
- Manager: "Import nothing" in the screening of a run takes a run that is out of scope, or of which no
  row passes, off the list of waiting runs. Rejecting every row of a table archives the rows and
  removes the table. "Import several" leaves a run with possible true changes to the user.
- Six interference causes now belong to a concept that other analytes share: the hemoglobin variants
  and carboxyhemoglobin of oxygen saturation to `hemoglobin_derivative`, the exogenous lipid emulsion
  of lactate to `lipemia`, and hematocrit or total hemoglobin of lactate, carboxyhemoglobin and INR
  to the new concept `hematocrit`. Cause names, cause ids, row ids and evidence are unchanged; the
  addresses of the four concepts that no longer exist lead to the new ones.
- Acetaminophen and eltrombopag (lactate) now belong to the concept `drug_interference`, and their old
  concept addresses lead there. Reverse pseudohyperkalemia (potassium) has a concept of its own; it
  stood with body fluids under `specimen_matrix`.
- Lactate: the rows on sodium fluoride / potassium oxalate tubes are a cause of their own,
  `lac.fluoride_oxalate_tube`. `lac.oxalate` keeps the rows on oxalate as a metabolite of ethylene
  glycol. Row ids and evidence are unchanged.
- Website: this page shows entries about the data and the website only. An entry about a tool of the
  maintainers opens with its name and a colon (Manager, Sessions, Importer, Tools) and is read in
  the repository's `CHANGELOG.md`.
- Web data layer, schema 1.3: the slim files carry `sign_conflict`, `change_in_words`,
  `measurand_variant`, `also_listed_under` and `source_id`; the detail files `also_listed_rows`,
  `doi_printed` and `identifier_note`.
- Sessions: the literature search of a run is as broad as the screening skill asks for, and is checked.
  The sessions get search tools of the manager's own (`manager/search_server.py`) that read a PubMed
  result to its end, page through Crossref, fetch abstracts together and follow similar articles,
  references and citing articles; none of this was possible with the tools they had. A search that
  gets no answer is made again. Every search and every record found is written down in the run
  (`01_screening/searches.jsonl`, `found_records.csv`), and the screening cannot be closed, nor its
  downloads queued, while a query family, an unread part, a follow-up or a screening decision is
  missing (`manager/search_check.py`). Before, a session could stop after a few queries.
- Manager: a run whose search found no eligible article is shown as finished (100 %, the stages it
  did not need are marked so) and as "Searched, no evidence found", not under Unfinished runs.
- Manager: reads of the archive and the database no longer wait for GitHub and the website; those are
  asked in the background. Screening the whole database takes a third of the time, and DOIs are
  checked in parallel. Publishing ends with the push; the website build is followed meanwhile.
- Manager: searches there is no room for wait on a list and start by themselves; several
  interferents of a screening list can be started, and several runs imported, in one step.
- Manager: undo the last change and bring back discarded ones; unsaved table changes are kept when the
  table is left; tables can be searched, sorted, opened at a row id and used with the keyboard.
- Manager: retraction check of every article, the content report with a way to each row,
  notifications, and a notice when the program was updated while it was open.
- Importer: a table is refused, with the row and column, when a row has the wrong number of cells,
  a direction or an appraisal is not a known word, or a percentage can be read in two ways.
- Importer: earlier rejections are proposed again when a run is imported a second time.
- Manager: up to ten research sessions can run at the same time. Each is tied to one run that the
  manager opens for it: the sandbox and the archive guard let it write into that run only, and it has
  its own skills, server list and scratch folder. All sessions share one pace towards PubMed and
  Crossref (`manager/search_gate.py`), and a request refused because of a database's limit is
  repeated instead of being reported as a failed search. Several sessions need version 3.3.0 of the
  archive tool; with an older one the manager runs one at a time.
- Identifiers corrected from the public record, without changing the tables: the four DOIs
  that did not resolve (118 rows) now carry the registered DOI in the derived data, nine DOIs
  whose rows carried another article's PubMed ID (taken from a source file name) carry their own,
  and two sources whose PDF prints no DOI have theirs. Each correction is recorded with the
  article, the method and the check in `meta/identifier_corrections.csv` (or, for the two
  recovered DOIs, `meta/references_enriched.csv`); `reference_origin` is `corrected` for them.
- Row ids: the manager records its own deletions and corrections in the ledger, so an id is
  never passed on by resemblance; a hand-made correction keeps an id only when no other row is
  as close. The build refuses to run without the ledger, the validator refuses a ledger from
  which ids of the last commit have vanished, and CI fails when a table was committed without
  its ids.
- Sessions: the file-editing tools are allowed for the session's own folder only (a bare
  "Write" allowed any path); the archive tool's folder and the Full-Text Fetcher's settings are
  closed to the session; keys and the search servers' settings cannot be read.
- Screening: criterion 17 is a contradiction only when the verdict agrees with neither the
  calculated nor the reported change. The pre-check judges verdicts against the APS of the run,
  recognises analytes by their common names, and says that rows already in the database are
  information for a repeated run.
- Manager: unattended sessions are confined by Claude Code's own sandbox. Their shell commands
  can write only into the session's folders and have no network access; in a Research session
  the archive tool alone runs outside it. `"sandbox": false` in the manager's config switches it
  off. The plan says which of the two applies.
- Manager: a Research session uses the manager's own copy of the three literature skills, made
  at every start from the copy on this Mac, with the inclusion rules of the database added
  (`manager/skill_rules.py`). The account's skills are not changed.
- Manager: an operation commits and undoes only its own files. A file changed by something else
  while the data layer is rebuilt stops the operation and is left as it is.
- Build: the written verdict is `not_computable` when the sentence says no change could be
  computed and `other` when it states the study's own call, whatever word it opens with. A bare
  number in an absolute-change cell of a pH table is read in pH units. A value followed by a
  bracketed interval, "of total Hb" or a square bracket keeps its unit; two values in two
  clauses are not read as one.
- Row ids are permanent. A row keeps its id when other rows are deleted or rejected and when
  one of its cells is corrected; the number of a removed row is never used again. The ledger
  `meta/row_ids.csv` (written by `scripts/rowids.py`, read and updated by the build, checked by
  the validator) holds every id ever given, active or retired. It was first written from
  release 0.4.1, so all 11,573 rows that existed then have the id they had there again: the
  1,959 rows whose number had shifted since that release are back at their archived id, and the
  412 ids are retired: those of 411 rows removed since, and of one row that was removed and is back
  under a new id. Links to a row made from the website between 0.4.1
  and this change may point to another row or to none.
- Absolute changes are brought to one unit per analyte, its reporting unit (the first recognised
  unit in the registry record's `unit`: mmHg for pO2 and pCO2, ng/L for troponin, ng/mL for
  digoxin, INR, pH, %, mmol/L). Only exact conversions are made: kPa and mmHg, ng/mL and ng/L,
  and nmol/L where the record gives the molar mass (`molar_mass`, set for digoxin: 780.949 g/mol,
  C41H64O14). Schema 1.2 adds `abs_change_std` and `abs_unit_std`; `abs_change` and `abs_unit`
  keep the value as read from the source. An absolute APS is in the reporting unit and is
  compared with the converted value, so one absolute APS covers every row that states an
  absolute change in a convertible unit (troponin 399 rows, 131 of them converted; digoxin
  1,963, 436 converted; pO2 305, 66 converted). The website shows the value printed in the
  source beside the converted one. Seconds are not converted to an INR. This replaces the unit
  list of the absolute APS introduced above; the evidence tables are unchanged.
- The default APS of an analyte can be an absolute value. Its registry record may carry
  `aps_absolute` and `aps_absolute_unit`; when it does, `exceeds_aps`, the per-analyte documents,
  the matrix and the concept pages judge its rows by their absolute change in that unit, and the
  website opens the analyte with that APS (the reader can still switch to a percentage,
  `?apsin=pct`). `analytes.csv` / `.json` gain `aps_kind`, `aps_absolute`, `aps_absolute_unit`.
  No analyte uses it yet: all nine defaults are still percentages.
- Manager: "Edit analyte" offers the default APS as Percent or Absolute (value and one of the
  recognised units), through the usual plan, build and local commit.
- The APS can be a percentage or an absolute value. On every analyte and interferent page the
  reader chooses "Percent" or "Absolute"; an absolute APS is entered with one of the units in
  which the rows report an absolute change (for example 0.03 pH, 1 % point of COHb, 0.2 INR,
  0.5 kPa) and is compared with the absolute change of each row, only for rows in that unit.
  Units are never converted: a row in another unit, or with no absolute change, is "not
  computable". The choice is kept in the URL (`?aps=0.03&apsin=abs&apsunit=pH`). The default
  APS of every analyte is still a percentage.
- Web data layer, schema 1.1: the slim files carry `abs_change`, `abs_unit` and
  `abs_change_source`, read from the "Absolute change" columns of the evidence tables. The
  evidence tables themselves are unchanged.
- "Exceeds the APS" is decided by calculation only: the absolute value of the row's change is
  greater than the APS (the percent change for a percentage, the absolute change in the same unit
  for an absolute APS). The per-analyte documents counted rows by the wording written during
  extraction; they now count by this rule and add the number of rows that cannot be judged. The
  website no longer shows a "recorded verdict"; such rows are "not computable". `aps_verdict`
  stays in the data as a record only.
- Manager: Publish works from `main` only, rebuilds and validates before sending, and says when
  program changes go out with the data. Discard keeps a backup reference first.
- Manager: the plan and the README now say plainly that the tool list of an unattended session
  is not a sandbox. Sessions are started with `--strict-mcp-config`.

### Fixed
- Sessions: the reference files and scripts of the screening and the extraction skill lie next to the
  manager's copy of the skill, where a session finds them. An article that a session reached by its DOI
  only is written into `found_records.csv` like any other.
- Website: the search looks for every word by itself, in the analyte's name and synonyms too, and
  takes British and American spellings as the same word ("troponin biotin", "haemolysis"). Row
  identifiers are no longer searched as text; a whole identifier finds its row.
- Website: a permalink is now `/row/?id=<row id>`, which answers HTTP 200. The older form
  `/row/<row id>/`, answered by the 404 page of the host, keeps working.
- Website: a row whose identifier was corrected says which DOI the source prints and why another is
  used; a copied citation holds only the registered DOI.
- Website: the filtered CSV has the citation, the full reference, the concentrations, baseline and
  final values and the notes, and opens with the right characters in spreadsheet programs.
- Website: How to cite no longer names the latest changelog version as the version shown; About and
  Methods no longer say that every row shows a change or is judged against the APS.
- Website: on narrow screens the header is one row with a menu that holds every page, the APS
  control folds away, and column definitions open with a tap.
- "Distinct references" counts one article once when some of its rows carry the DOI and others only
  the PubMed ID.
- Build: pyarrow is pinned to one version. Structure document: the sentence on which screening
  criteria are applied agrees with its table.
- Build: the reporting unit of an analyte is read with the same spellings as the evidence cells
  ("mm Hg", "pg/mL", "µg/L"), and is not taken from brackets when the first unit of the Unit text
  is one the build does not read ("mg/L (ng/mL)").
- Manager: after a rebuild only files the build writes are put back to their committed copy,
  and each is named in the log; a publish stops if anything else changed while it rebuilt. A
  session started by the previous version is still recognised. While another copy of the
  manager works on the repository, plans say so instead of asking to commit or discard.
- Website: a link that names a unit other than the analyte's reporting unit is read in the
  reporting unit, without its number; the reporting unit is no longer written into links.
- Tools: tests for the rules that read cells, units and conversions (`manager/tests/test_rules.py`).
- Manager: a session is recognised by process id and start time, so a reused process id is not
  taken for a running session; Stop waits for the session to end and forces it if needed.
- Manager: a plan made on another commit is refused; one manager per repository at a time; the
  research view no longer shows another analyte's run as the session's; a model is marked
  unavailable only when the answer says so (not at a usage limit or offline); session logs with
  Unicode line separators are read whole; copied MCP definitions are private to the user; the
  interference list matches analytes by name without a bracketed qualifier, not by word subsets.
- Data dictionary: the direction columns hold arrows, and "Clinically significant effect?" holds
  Borderline, not Partial. Structure document: the browser reader is no longer called DuckDB-WASM.
- Website: the Downloads page no longer says a release is yet to be published.
- Build: a DOI that contains parentheses is no longer cut at the first closing parenthesis
  (`10.1016/S0379-0738(03)00011-2` was published as `10.1016/S0379-0738(03`). 149 rows of two
  sources now carry their whole DOI. The evidence tables are unchanged.
- Build: `aps_verdict` is read from the opening of the text, "Significant" or "Not significant",
  which is the verdict the extraction wrote; the rest of the sentence often names another limit.
  Only a text without that opening is read by its words, where "does not exceed" is not
  `exceeds`. The record now holds 6,055 `exceeds`, 3,036 `within` and 689 `other` (it held 5,791,
  1,995 and 1,274). The inclusion screening reads the verdict with the same rule.
- Build: the rules that read a DOI, the written verdict and an absolute change out of a cell
  live in one module, `scripts/textrules.py`, used by the build and the screening alike. An
  absolute change is not read from a range, several values, a rate, a thousands separator or an
  exponent; an unsigned number followed by "decrease" is negative; a decimal comma is read.
- Website, absolute APS: the chart is drawn before a value is entered; a row reported in another
  unit shows its own change instead of "Not reported"; an unusable entry is refused in words;
  changing the unit asks for a new value; a link without a unit is completed with the unit used.
- Manager: Publish, Discard and Update re-check the repository when they start and never remove
  a file they did not make; a rebuild no longer leaves regenerated documents behind as
  "uncommitted changes"; a job still running in another copy of the manager is reported as such,
  not as interrupted; quitting during the wait for the website build ends at once; session
  identity no longer depends on locale or time zone.
- Manager: a rollback now restores staged changes too (it used to leave them when the commit
  itself failed, while reporting "Restored"), and reports a restore only after verifying it.
- Manager: an operation stops before touching anything when the repository changed between the
  plan and its confirmation.
- Manager: quitting the app while an operation runs no longer cuts it off; the back end finishes
  it first. An operation interrupted by a kill or power loss is reported at the next start, with
  a confirmed "Restore…" to the last commit.
- Manager: a research run whose download closed with missing papers counts as complete.

### Added
- Website and data: rows whose stated direction contradicts the sign of their percent change (26 today,
  most of them macrotroponin on troponin, where a removal experiment is recorded as baseline and
  final) carry a derived flag, `sign_conflict`. They are drawn with their own mark, counted under
  no direction and left out of minimum, median and maximum, each time with a visible count. No
  sign is changed.
- Website: shares show the number of numeric results and of distinct sources behind them, in the
  rankings, the matrix, the strip chart and every table view. A cause with fewer than five numeric
  results or a single source is marked as thin evidence and listed after the others.
- Website: a row without a percent change shows its absolute change and unit, or that the change is
  stated in words; "Not reported" is left for rows that state nothing (`change_in_words`).
- Website and data: a label and a filter for the form of an analyte, read from the wording of the
  row by a rule in the registry (`VARIANTS`): troponin I and T; INR, prothrombin time in seconds,
  ratio or percent. Wordings that name none are "not specified". Rows, verdicts and APS are
  unchanged (`measurand_variant`).
- Website: the four fields of the study appraisal are filters and optional columns; a further
  filter finds rows by their notes.
- Website and data: rows whose numbers also stand in another table of the same analyte, from the
  same source, say so and name those rows (`also_listed_under`, `also_listed_rows`). They are possible
  repeats, not proven ones; no total changes. Methods states how many there are.
- Website: a list of the distinct sources of every analyte, interferent and concept, with row
  counts and an RIS export; `parquet/sources.parquet` holds one row per source.
- Website and data: the date and commit of the last change to the data, and the row count, in the
  footer, on How to cite, on analyte pages and on every line of a downloaded CSV (`data_version`
  in the manifest). The date is the commit date, so a commit always builds the same files.
- Website: "Report a problem with this row" opens a GitHub form with the row filled in; a schema.org
  description of the data set for search engines.
- Build: `build/content_report.csv` is kept as an artifact of the build workflow, and
  `scripts/audit_evidence.py` fails when a row has no citation or no data.
- Inclusion screening: eight criteria. Seven point a row out for the maintainer and never reject
  by themselves: 11 comparator or control arm written as the interferent, 12 the same
  measurement under another cause, 13 identifiers of the source that disagree, 14 sign against
  direction, 15 calculated against reported change, 18 secondary citation, 19 simulated or
  calculated value. One rejects: 16 the article has been retracted (asked of Crossref with the
  optional online check; only DOIs are sent). Criterion 17 no longer judges a sentence that
  states the study's own call or says the APS cannot be applied. No existing row is removed:
  the criteria act on new imports and when a table is screened on demand.
- `scripts/screen_table.py`: a pre-check of an extraction table against the same criteria,
  before anything is imported. It changes nothing.
- Manager: a Research session is told the inclusion rules of the database (human specimens
  only, the analyte's specimen, one measurement under one cause, no comparator arm as a row,
  the form of the absolute change and of the verdict) and runs the pre-check after extraction.
- The content report and the screening read their row-level rules from one place
  (`scripts/textrules.py`); the report gains `secondary_source` and `modelled_value`.
- Build: `scripts/check_content.py`, a content report. It lists rows where two statements of
  the same row or source disagree (a PMID with two DOIs, a DOI split by a space, citation and
  full reference naming different authors, a written verdict against its number, sign against
  direction, calculated against reported change, one measurement in two tables, a comparator
  arm stored as the interferent). It writes `build/content_report.csv`, prints a summary in the
  build, changes nothing and never fails the build. The Manager shows its summary line in the
  log of every operation.
- Manager: an **Effort** choice next to the model in the Research form and in the Literature
  screening form (default, low, medium, high, extra high, maximum), passed to Claude Code as
  `--effort`. The confirmation plan and the session line name the model and the effort.
- Manager: a **Literature screening** section. Given only an analyte, it starts the maintainer's
  `laboratory-interference-discovery` skill as an unattended Claude Code session that searches
  PubMed and Crossref (through their MCP servers) for everything reported to interfere with the
  analyte's measurement. Fast search or deep search, chosen explicitly; a search can be stopped,
  continued, and a fast search continued as a deep one. Progress and the skill's coverage and
  table checks are shown, and the result is downloaded as an Excel workbook, as CSV (interference
  list, evidence table) and as the report. It does not touch the database.
- Manager: **plan usage** and **completion** in the Research and Literature screening sections.
  Usage is what Claude Code reports during a session for the 5-hour and 7-day windows, shown with
  the time of the report. Completion counts the finished steps of the run (categories and
  interferents searched, table, checks, report; or the five pipeline stages).
- Manager: a session that ended with an error shows the error itself.
- Manager: from the interference list to Research. Every interferent has a "Research..." button
  that opens the Research form with analyte and interferent filled in, and the list shows which
  interferents have been researched, are in the archive, or are in the database. The list itself
  never enters the repository.

## 0.4.2 - 2026-11-26

### Added
- `manager/` - a macOS desktop app for maintaining the database. It shows the database on this
  Mac, on GitHub and on the website, lists archive runs that are not imported yet, and imports,
  changes, deletes and publishes. Every change is described and confirmed first and is undone if
  the build, the validation or the audit fails. Built with `manager/build_app.sh`.
- `scripts/import_archive.py --commit-only` (commit locally, do not push), and a warning when a
  newer version of a table has fewer rows than the one it replaces.
- **Inclusion screening** (`scripts/screening.py`): rejection criteria applied row by row, with a
  concrete reason for every rejection. Automatic: no findable source (1), no citation (2), no
  evidence (3), duplicate row (8), malformed or unknown DOI (9), recorded verdict contradicting
  the numeric change (17). Decided by hand: wrong analyte (4), wrong document (5), out of scope
  (10). The importer applies it with `--screen`; the manager screens every import, any table and
  the whole database. Rejections need confirmation and are archived in `meta/rejected_rows.csv`.
- Two more rejection criteria, both automatic. **21, animal studies**: a row whose sample type
  says the specimen is animal is rejected; reagents and interferents of animal origin are not
  mistaken for it. **22, specimen**: a row whose specimen is not the one the analyte is defined
  for (its `system`) is rejected, for example venous blood for an analyte defined in arterial
  blood; where the interferent is itself about the specimen the row is only pointed out.
- Manager: edit an analyte (name, system, unit, kind of property, APS, synonyms), delete an
  analyte, rename an interference cause or move it to another concept.
- Manager: a **Research** section that starts the literature pipeline (search, full-text download,
  extraction into the archive) as an unattended Claude Code session with the maintainer's own
  skill, shows its progress and stages, and can stop or continue it. It checks beforehand that
  Claude Code, the search servers, the archive tool, Firefox and the converter are in place. The
  session never touches the database; a finished run is imported from "New from archive".
  The model can be chosen from every model the installed Claude Code knows (read from the
  program itself, not a fixed list), after an optional check of which ones work for the account.

### Fixed
- Manager: the app showed "Load failed" when its back end had stopped. It now restarts the back
  end and reloads by itself, and says what happened in the meantime.
- Manager: "Refresh" and "Rescan" ask GitHub again instead of using a 45-second-old answer.
- Manager: a run imported with rows left out by the criteria no longer shows as waiting for an
  update; a run whose rows were all left out is shown as such.
- Manager and importer: uncommitted changes are detected without touching the git index.
- `manager/tests/run.sh`: an end-to-end test of every operation, including a forced failure.
- Screening, criterion 22: an analyte's system that names blood next to serum or plasma
  ("Plasma or blood") was read as serum or plasma only, so whole-blood rows were rejected.
  A system is now read as the definition it is: every matrix it names is accepted. The
  manager's forms show, while a system is typed, what it accepts and rejects.
  `manager/tests/test_screening.py` tests the rejection rules directly.
- Website: the address of every data file now carries the build version. Before, a browser
  could show a freshly deployed page with data it had cached up to ten minutes earlier, so a
  returning visitor saw old row counts next to new ones.

### Changed
- The database is now named **EFLM Laboratory Error Database** and is marked as a **Beta version** on the
  website, in the README and in STRUCTURE.md. It was called C-LED (Clinical Laboratory Error
  Database) before. The repository name, the file names and the identifiers are unchanged.

### Fixed
- The APS type was described as "allowable total error (relative)". It is an **allowable bias
  (relative)**: corrected in `meta/analytes.*`, every analyte record and page, STRUCTURE.md and
  the website (analyte pages, Methods, About). No APS value and no verdict changed.

## 0.4.1 - 2026-11-26

Archival release. No change to the data, the build or the website since 0.4.0.

### Changed
- The repository is linked to Zenodo, which archives each published release from this one on.
  0.4.0 was published before the link existed and is therefore not archived there.
- `meta/zenodo.json` records the DOIs Zenodo issued (all versions: 10.5281/zenodo.24561393;
  0.4.1: 10.5281/zenodo.24561394). The README and the website's How to cite page show them.

## 0.4.0 - 2026-11-26

The database gets a website, and a one-command import from the literature archive.

### Added
- **Website** at <https://hikmetc.github.io/c-led-database/>, a static site under `site/`
  (SvelteKit, Svelte 5, TypeScript) that reads only the web deploy set, directly in the
  browser, with a small JavaScript Parquet reader (hyparquet).
  - Pages: overview with a concept x analyte matrix, analyte, interferent, concept, search,
    row permalink (also shown as a drawer), about, methods, data dictionary, how to cite,
    changelog, downloads.
  - Custom APS per analyte, kept in the URL; rows without a numeric change are never
    recomputed and never shown as zero.
  - Effect charts on a symmetric log scale, with a clipped linear alternative that marks and
    counts the values beyond the axis instead of dropping them.
  - Driven by `parquet/manifest.json`: a new analyte appears with no code change, which a
    growth test verifies against a fake analyte that exists only in that test build.
  - No analytics, no cookies and no third-party requests.
  - Fast first chart: a page needs only its own Parquet file (20-90 kB), preloaded with the
    HTML. An earlier build queried the files with DuckDB-WASM, whose 8 MB download delayed the
    first chart by a minute or more on a slow connection; it was replaced. Files above 4 MB are
    read over HTTP range requests, with a whole-file fallback.
- `.github/workflows/pages.yml` - rebuilds the data, builds and tests the site (unit tests,
  end-to-end tests with accessibility checks) and deploys it to GitHub Pages on every push.
- `scripts/import_archive.py` - imports one extraction run of the literature archive: checks
  the table, registers it, prunes, rebuilds, validates, undoes everything on failure, and asks
  before it commits and pushes.
- `build/stats.json` - new `references` and `by_reference_status`, so the website can show
  reference coverage without querying the Parquet files.

### Changed
- README and STRUCTURE.md describe the website, its data contract and the importer. The
  earlier advice to query with DuckDB-WASM from a CDN is replaced by what the site does.

### Open
- About, Methods and How to cite carry clearly marked TODOs where the repository holds no
  information: authors, affiliations, funding, intended use, literature search and selection
  methods, the rationale of each APS, and a formal citation.

## 0.3.0 - 2026-11-26

A Parquet web layer, built to stay small and fast as the database grows at least fifty-fold.

### Added
- `build/parquet/` - the only data the website reads, built by `scripts/parquet_export.py`:
  - `slim_all.parquet` - every row, the columns a table, facets, charts and the custom-APS logic
    need, typed (`pct_change` is a real number, `plottable` and `exceeds_aps` are booleans),
    sorted by analyte and interferent so filters skip whole row groups.
  - `slim/<analyte_id>.parquet` - the same columns for one analyte.
  - `detail/<analyte_id>.parquet` - `row_id` plus every source column, sorted by `row_id` in
    2,000-row groups, so opening one evidence row reads one row group rather than the file.
  - `manifest.json` - schema version, every file, row counts, byte sizes and column types, so a
    site never hard-codes analytes.
- The web deploy set (2.61 MB today) replaces a 160 MB JSON-and-SQLite build as the
  published data. Measured on this data, Parquet is about 40 times smaller than the same rows as
  JSON; a fifty-fold growth projects to well under 100 MB against GitHub Pages' 1 GB limit.
- `meta/data_dictionary.*` - new `parquet_column`: the snake_case Parquet name of every source
  column. `Analyte`, `Interferent` and `doi` map to `analyte_verbatim`, `interferent_verbatim`
  and `doi_as_printed`, so they cannot be confused with normalised slim fields.
- `requirements.txt` - pyarrow, the only dependency of the build.

### Validation
- An evidence CSV over 90 MiB now fails the build (GitHub rejects files over 100 MiB); over
  50 MiB it warns.
- The Parquet layer is checked against the evidence: equal row counts across slim, detail,
  `slim_all` and the manifest, one slim file per analyte, unique `row_id`, every listed file
  present. A stale layer fails the build.
- The web deploy set fails the build above 900 MB and warns above 500 MB.
- `CLED_REQUIRE_PARQUET=1` (set in CI) makes a missing Parquet layer a hard failure. Without
  pyarrow a local build skips the layer with a notice and removes any stale copy.

### Changed
- CI installs `requirements.txt`, requires the Parquet layer, runs the evidence audit, uploads
  only the web deploy set as an artifact, and attaches `cled-parquet.zip` to releases instead
  of the SQLite file (which would outgrow the 2 GiB release-asset limit).
- README and STRUCTURE.md document the Parquet layer, the deploy set, which file each view
  reads, and the new invariants. The SQLite database and the JSON shards are now internal or
  legacy and are never published.

## 0.2.0 - 2026-11-25

Evidence-integrity pass: every row must be backed by a cited source that actually
supplied data.

### Removed - 33 rows that carried no evidence
Rule applied: **a row with no value in any of the 11 data fields is not evidence.**
The 11 fields are direction of effect, the four change fields, magnitude, baseline and
final concentration, interferent concentration, platform/method and analyzer.
All removed rows are archived with their full 29 columns in `meta/removed_rows.csv`.

Why each group was removed:
- 6 rows citing scanned PDFs with no text layer, from which nothing could be read.
- 6 rows citing a journal masthead or editorial-board front-matter page instead of the article.
- 5 rows citing Clin Lab articles whose PDF carried no article text.
- 1 row citing a Blood classified-advertisement page instead of the 2006 ASH abstract.
- 1 row citing a publisher permissions sheet instead of the Morgan article.
- 1 row citing an FDA bioequivalence guidance that contains no digoxin or uzara data.
- 5 rows where the cited source reports salicylate interference for **chloride** (or for the
  carbonate electrode), not for pH.
- 2 rows where the cited source did not measure the analyte at all (L-lactate instead of pH;
  no COHb content in the Hb Bassett paper).
- 1 row where the source lists leucocyte larceny under pO2 only, with the pCO2 cell left blank.
- 2 further coverage rows with no extracted values.

### Consequences
- Evidence rows: 11,982 -> 11,949. Rows carrying a numeric effect size are unchanged at 6,607,
  so no quantitative evidence was lost.
- Two evidence tables became empty and were deleted, together with their canonical interferents:
  - `ph_blood` **salicylate** - every row described chloride, not pH interference.
  - `carboxyhemoglobin_blood` **hemoglobin Bassett** - the cited paper contains no COHb content.
  - Evidence tables: 119 -> 117. Interference causes: 138 -> 136.
  - Their full-text PDFs are kept in the local working copy in case usable evidence is found later.

### Added
- `meta/removed_rows.csv` - every removed row in full, with the reason.
- `meta/pdf_issues.csv` - PDFs that hold the wrong document or are duplicates.
- `meta/references_enriched.csv` grew to 13 entries: identifiers recovered from the PDF title
  page, from PubMed, or from publisher article identifiers encoded in file names, each with
  its resolution method and what it was verified against.
- `scripts/audit_evidence.py` - re-runnable audit: citation present, identifier present,
  data present, and no row left citing a document that supplied nothing.
- `scripts/prune_unevidenced_rows.py` - the rule above, re-runnable on new analytes.

### Reference coverage after the pass
- 0 rows without a citation.
- 0 rows without a DOI, a PubMed ID or a full reference, except 5 rows whose sources are a
  conference poster, a journal letter not indexed in PubMed, and a book chapter; all three
  carry complete author, title and venue details.
- 0 rows that both lack data and cite a document that supplied nothing.

## 0.1.0 - 2026-11-25

First structured release of the C-LED database: 8 analytes, 138 interference causes,
119 evidence tables, 11,982 evidence rows, 814 distinct references.

### Data
- All 119 evidence tables verified to share one identical 29-column header; all valid UTF-8;
  no duplicate rows.
- `potassium_order_of_draw_extraction.csv` converted from the original Apple Numbers file
  (10 rows, same 29 columns, same 0.4% APS). The `.numbers` original is kept locally.
- UTF-8 BOM stripped from 5 tables (`digoxin_DLIS`, `digoxin_glycoside`, `digoxin_haemolysis`,
  `digoxin_spironolactone`, `inr_anticoagulant_contamination`); a BOM breaks the first column
  name for CSV readers. No content changed.
- The undocumented `XX ` prefix removed from three `ph_blood` table names.
- File and folder names normalised for portability: spaces to underscores, non-ASCII hyphens to
  ASCII, over-long paths shortened. Every rename is recorded in `meta/rename_map.csv`.

### Added - controlled vocabulary and join keys
- `meta/interferents.csv`: 138 canonical interference causes with stable ids
  (`<analyte_id>.<key>`) and a cross-analyte `concept`.
- `meta/interferent_synonyms.csv`: all 1,147 verbatim interferent wordings mapped to a canonical
  id. This is the join key that makes facet filtering possible; the same cause is worded many
  different ways across papers.
- `meta/table_index.csv`: evidence table to default interferent id, flagging the tables that
  carry wording-level overrides because they genuinely cover several distinct causes.
- `meta/analytes.csv` / `.json` and `<analyte>/<analyte>_analyte.csv`: component, system,
  kind of property, unit and the selected APS, as data rather than prose.
- `meta/data_dictionary.csv` / `.json`: definitions of all 29 source columns, verified against
  the real header by `scripts/validate.py`.
- `meta/references.csv`: 814 distinct references with DOI and PubMed ID.
- `meta/references_enriched.csv`: 2 references recovered via PubMed for rows whose source PDF had
  no text layer, recorded separately with provenance rather than written into the source tables.
- `meta/known_gaps.csv`: the 7 rows whose source document carries no usable identifier.

### Added - derived build (generated, not committed)
- `build/cled.sqlite`: `analyte`, `interferent`, `evidence`, `reference_` and an FTS5 full-text
  index, with a stable `row_id` per row.
- Normalised fields for filtering and charting: `direction`, `pct_change` (signed percent),
  `plottable`, `aps_percent`, `aps_verdict`, `exceeds_aps`, `doi`, `pmid`, `reference_status`,
  and the four appraisal fields with consistent casing.
- `build/slim/<analyte_id>.json` and `build/evidence/<analyte>/<interferent>.json`, sharded so
  neither the repository nor a single HTTP response grows without bound as analytes are added.
- `build/stats.json` for dashboards; `build/manifest.json` and `build/slim/index.json` as shard
  manifests; `build/schema.sql`.

### Added - repository plumbing
- `scripts/build_all.py` rebuilds everything from the CSVs and never writes to them;
  `scripts/validate.py` fails on an unregistered table, an orphan interferent id, a duplicate
  `row_id`, a row-count mismatch, a non-portable path or a committed PDF.
- `.github/workflows/build.yml` builds and validates on every push, uploads the dataset as an
  artifact, and attaches `cled.sqlite` plus a JSON bundle to published releases.
- `.gitignore` keeps `build/` and all local-only material out of git.

### Not distributed
- Full-text PDFs (1,632 files, 1.3 GB) are publisher copyright and stay in the local working
  copy only. Every row carries a DOI, a PubMed ID or a full reference instead.
- `analyte_level/` and `other_formats/` working files stay local; their machine-readable
  equivalents are `meta/` and `<analyte>/<analyte>_analyte.csv`.

### Known limitations
- `pct_change` is present for 6,607 of 11,982 rows (55%). Many sources report an effect only in
  words or only in absolute units. Use the `plottable` flag; never read a missing value as zero.
- `Significant-bias threshold` is the source study's own criterion and is "not reported" in
  7,213 rows. It is not the database APS.
- `row_id` is stable while rows are appended to a table, not if rows are inserted in the middle.
