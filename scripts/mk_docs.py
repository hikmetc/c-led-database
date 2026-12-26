# -*- coding: utf-8 -*-
import csv, glob, json, os, sqlite3, sys, collections

def aps_text(a):
    """The default APS of an analyte as text: "1.5%" or "0.03 pH"."""
    return f"{a['aps_absolute']} {a['aps_absolute_unit']}" if a.get("aps_kind") == "absolute" else f"{a['aps_percent']}%"


def gen(root, distributed):
    META = os.path.join(root, "meta"); BUILD = os.path.join(root, "build")
    an = json.load(open(os.path.join(META, "analytes.json"), encoding="utf-8"))
    inter = list(csv.DictReader(open(os.path.join(META, "interferents.csv"), encoding="utf-8")))
    st = json.load(open(os.path.join(BUILD, "stats.json"), encoding="utf-8"))
    dd = list(csv.DictReader(open(os.path.join(META, "data_dictionary.csv"), encoding="utf-8")))
    con = sqlite3.connect(os.path.join(BUILD, "cled.sqlite"))
    rows = con.execute("SELECT count(*) FROM evidence").fetchone()[0]
    refs = con.execute("SELECT count(*) FROM reference_").fetchone()[0]
    tot_int = sum(a["interferent_count"] for a in an)
    tables = sum(a["evidence_tables"] for a in an)
    with_id = con.execute("SELECT count(*) FROM evidence WHERE doi IS NOT NULL OR pmid IS NOT NULL").fetchone()[0]
    plott = sum(st["plottable_by_analyte"].values())

    # ---------------- per-analyte markdown ----------------
    for a in an:
        k = a["analyte_folder"]
        ints = [i for i in inter if i["analyte_folder"] == k and int(i["evidence_rows"]) > 0]
        ints.sort(key=lambda i: -int(i["evidence_rows"]))
        q = con.execute("SELECT count(*), sum(plottable), sum(exceeds_aps=1),"
                        " sum(exceeds_aps=0), sum(doi IS NOT NULL), sum(pmid IS NOT NULL)"
                        " FROM evidence WHERE analyte_folder=?", (k,)).fetchone()
        L = [f"# {a['component']} ({a['system']})", "",
             "## Analyte", "",
             f"- **Component:** {a['component']}",
             f"- **System (matrix):** {a['system']}",
             f"- **Kind of property:** {a['kind_of_property']}",
             f"- **Reporting unit:** {a['unit']}",
             f"- **Analyte id:** `{a['analyte_id']}`",
             f"- **Other spellings in the literature:** {a['synonyms']}", "",
             "## Analytical performance specification", "",
             f"- **Selected APS:** {aps_text(a)} ({a['aps_type']})"]
        if a["aps_note"]: L.append(f"- **Note:** {a['aps_note']}")
        L += ["",
             (f"The APS of this analyte is an absolute value. A row exceeds it when the absolute value of its "
              f"absolute change, reported in {a['aps_absolute_unit']}, is greater than the APS; nothing else decides it. "
              f"A change reported in another unit of the same kind is converted first. A row with no absolute change, "
              f"or one that cannot be converted, cannot be judged and is counted as such. "
              if a.get("aps_kind") == "absolute" else
              f"A row exceeds the APS when the absolute value of its numeric percent change is greater "
              f"than the APS; nothing else decides it. A row without a numeric percent change cannot be "
              f"judged and is counted as such. ") + f"The machine-readable record is "
             f"`{k}_analyte.csv`; the derived build also carries `pct_change` per row, so a site can "
             f"re-judge every row against a user-supplied APS instead of this one.", "",
             "## Contents", "",
             f"| | |", "|---|---|",
             f"| Interference causes | {len(ints)} |",
             f"| Evidence tables | {a['evidence_tables']} |",
             f"| Evidence rows | {q[0]:,} |",
             f"| Rows with a numeric percent change (plottable) | {q[1]:,} |",
             f"| Rows exceeding the {aps_text(a)} APS | {q[2] or 0:,} |",
             f"| Rows within the {aps_text(a)} APS | {q[3] or 0:,} |",
             f"| Rows that cannot be judged against it | {q[0] - (q[2] or 0) - (q[3] or 0):,} |",
             f"| Rows with a DOI | {q[4]:,} |",
             f"| Rows with a PubMed ID | {q[5]:,} |", "",
             "## Interference causes", "",
             "| interferent_id | Interferent | Concept | Rows |", "|---|---|---|---|"]
        for i in ints:
            L.append(f"| `{i['interferent_id']}` | {i['interferent_canonical']} | "
                     f"`{i['concept']}` | {i['evidence_rows']} |")
        L += ["", "## Files", "",
              f"- `{k}_analyte.csv` - the analyte record: component, system, unit, selected APS.",
              f"- `{k}_interferent_list.csv` - the {len(ints)} interference causes, with ids and concepts.",
              "- `database/` - the source evidence tables, one CSV per interferent, "
              "all sharing the same 29 columns (see `meta/data_dictionary.csv`)."]
        if not distributed:
            pdfs = sorted(glob.glob(os.path.join(root, k, "fulltext_pdfs", "*")))
            npdf = len(glob.glob(os.path.join(root, k, "fulltext_pdfs", "*", "*.pdf")))
            L.append(f"- `fulltext_pdfs/` - {npdf} full-text PDFs in {len(pdfs)} interferent "
                     "subfolders. Local only: not distributed and excluded by `.gitignore`.")
            al = sorted(os.path.basename(p) for p in glob.glob(os.path.join(root, k, "analyte_level", "*")))
            of = sorted(os.path.basename(p) for p in glob.glob(os.path.join(root, k, "other_formats", "*")))
            if al: L.append("- `analyte_level/` - working interferent lists and APS documents (local only): "
                            + ", ".join(f"`{x}`" for x in al))
            if of: L.append("- `other_formats/` - non-CSV source files (local only): "
                            + ", ".join(f"`{x}`" for x in of))
        L.append("")
        open(os.path.join(root, k, f"{k}.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")

    # ---------------- README ----------------
    name = "c-led-database" if distributed else "c-led database (local working copy)"
    WEBSITE = "https://hikmetc.github.io/c-led-database/"
    R = [f"# EFLM Laboratory Error Database", "",
     "**Beta version.** Structured, source-cited evidence on how "
     "interferents bias clinical laboratory measurements, judged against an analytical performance "
     "specification (APS) for each analyte.", "",
     f"**Website: <{WEBSITE}>** - browse, filter, chart and download the evidence.", ""]
    zen_path = os.path.join(META, "zenodo.json")
    if os.path.exists(zen_path):
        zen = json.load(open(zen_path, encoding="utf-8"))
        if zen.get("concept_doi"):
            R += [f"**Archive: <https://doi.org/{zen['concept_doi']}>** - every released version on Zenodo; "
                  "this DOI always resolves to the latest one.", ""]
    R += [
     "| | |", "|---|---|",
     f"| Analytes | {len(an)} |",
     f"| Interference causes | {tot_int} |",
     f"| Evidence tables (CSV) | {tables} |",
     f"| Evidence rows | {rows:,} |",
     f"| Rows with a numeric effect size | {plott:,} |",
     f"| Distinct references | {refs:,} |",
     f"| Rows with a DOI or PubMed ID | {with_id:,} |",
     "", "## Analytes", "",
     "| Folder | Component | System | Unit | APS | Causes | Tables | Rows |", "|---|---|---|---|---|---|---|---|"]
    for a in an:
        R.append(f"| `{a['analyte_folder']}` | {a['component']} | {a['system']} | {a['unit']} | "
                 f"{aps_text(a)} | {a['interferent_count']} | {a['evidence_tables']} | {a['evidence_rows']:,} |")
    R += ["", "## Layout", "", "```", ("c-led-database/" if distributed else "c-led database/"),
     "|-- README.md",
     "|-- meta/                        registries and vocabulary (committed, small)",
     "|   |-- analytes.csv/.json       one record per analyte: component, system, unit, APS",
     "|   |-- interferents.csv         canonical interference causes with stable ids",
     "|   |-- interferent_synonyms.csv every verbatim wording -> canonical id  (the join key)",
     "|   |-- table_index.csv          evidence table -> default interferent id",
     "|   |-- data_dictionary.csv/.json definition of all 29 source columns",
     "|   |-- references.csv           distinct references with DOI / PubMed ID",
     "|   |-- references_enriched.csv  references recovered outside the source tables, with provenance",
     "|   |-- known_gaps.csv           rows whose source carries no usable identifier",
     "|   `-- file_index.csv           one row per evidence table",
     "|-- scripts/                     the build: registry.py + build_*.py + validate.py",
     "|-- <analyte>/",
     "|   |-- <analyte>_analyte.csv    the analyte record (incl. the selected APS)",
     "|   |-- <analyte>_interferent_list.csv  this analyte's causes, with ids",
     "|   |-- <analyte>.md             human-readable summary",
     "|   `-- database/*.csv           the evidence tables (29 columns, never modified by the build)"]
    if not distributed:
        R += ["|   |-- fulltext_pdfs/         local-only full-text PDFs, one folder per interferent",
              "|   |-- analyte_level/         local-only working files",
              "|   `-- other_formats/         local-only non-CSV sources"]
    R += ["`-- build/                       GENERATED, never committed (see .gitignore)",
     "    |-- parquet/                 THE WEB LAYER - the only data the website publishes",
     "    |   |-- manifest.json        schema version, files, row counts, byte sizes, columns",
     "    |   |-- slim_all.parquet     every row, slim columns, sorted by analyte and interferent",
     "    |   |-- slim/<analyte_id>.parquet    table, filter and chart columns, per analyte",
     "    |   |-- detail/<analyte_id>.parquet  every source column, sorted by row_id, per analyte",
     "    |   `-- sources.parquet      one row per distinct source: identifiers and reference text",
     "    |-- analytes.json interferents.json stats.json   small registries, also published",
     "    |-- cled.sqlite              internal: feeds the docs and the checks, never published",
     "    `-- slim/, evidence/, evidence_slim.json   legacy JSON, never published",
     "```", "",
     "## Build", "", "```bash",
     "pip install -r requirements.txt     # pyarrow, for the Parquet web layer",
     "python3 scripts/build_all.py        # rebuilds meta/ and build/ from the CSVs",
     "python3 scripts/validate.py         # integrity checks only",
     "```", "",
     "Without pyarrow the build still runs and skips the Parquet layer with a notice. CI sets "
     "`CLED_REQUIRE_PARQUET=1`, which makes a missing or inconsistent Parquet layer a hard failure.", "",
     "The source CSVs are the single source of truth and the build never writes to them. "
     "`build/` is regenerated from scratch each time and is **not committed**: it is produced by "
     "CI (`.github/workflows/build.yml`) on every push, uploaded as a workflow artifact, and "
     "attached to published releases. Committing it would add a fresh multi-megabyte blob to git "
     "history on every rebuild and would eventually hit GitHub's 100 MB per-file limit.", "",
     "## Adding an analyte", "",
     "1. Create `<analyte>/database/` and drop in the evidence tables, using the same 29 columns.",
     "2. Add the analyte to `ANALYTES`, its causes to `CANON`, and its tables to `TABLE_MAP` in "
     "`scripts/registry.py`. Add wording rules to `OVERRIDES` only for a table that genuinely "
     "covers several distinct causes.",
     "3. Run `python3 scripts/build_all.py`. `validate.py` fails if a table is unregistered, a row "
     "cannot reach a canonical cause, or a row_id is not unique.", "",
     "## Importing a run of the literature archive", "",
     "`scripts/import_archive.py` does the three steps above for one extraction run of the "
     "literature archive, then publishes it:", "",
     "```bash",
     ".venv/bin/python scripts/import_archive.py <run folder | topic folder | extraction table>",
     "```", "",
     "It picks the latest version of the run's extraction table, checks its 29 columns, works out "
     "the analyte and the interferent (asking for anything it cannot work out: it never invents a "
     "name, a concept or an APS), copies the table into `<analyte>/database/`, registers it in "
     "`scripts/registry.py`, removes rows without evidence, rebuilds and validates. If anything "
     "fails, every change is undone. It then shows a summary and asks before it commits and "
     "pushes. Only the CSV is copied; PDFs and other archive files stay where they are. "
     "`--dry-run` shows the plan without changing anything; `--no-push` stops before the commit.", "",
     "## The manager app", "",
     "`manager/` holds a small macOS app for maintaining the database: it shows what is on this "
     "Mac, on GitHub and on the website, lists the archive runs that are not in the database yet, "
     "and lets you import, change, delete and publish. Every change is described first and carried "
     "out only after you confirm; a failed change is undone. Build it with `manager/build_app.sh`; "
     "see `manager/README.md`.", "",
     "## The website", "",
     f"<{WEBSITE}> is a static site in `site/` (SvelteKit), deployed to GitHub Pages by "
     "`.github/workflows/pages.yml` on every push that changes the data, the scripts or the site. "
     "The workflow rebuilds the data layer from the CSVs, builds the site from it, runs the unit "
     "and end-to-end tests, and deploys. Nothing generated is committed.", "",
     "How it works: the pages are prerendered and readable without JavaScript. The browser reads "
     "the Parquet files directly with a small JavaScript Parquet reader (hyparquet) and does all "
     "filtering, counting and charting in memory, so a chart needs only the analyte's own file "
     "(20-90 kB) and no database engine has to be downloaded first. Files above 4 MB are read over "
     "HTTP range requests instead of whole. The site makes no third-party request and uses no "
     "analytics or cookies. Everything is driven by `parquet/manifest.json`: a new analyte appears "
     "on the site with no code change.", "",
     "Local development (build the data layer first, see above):", "",
     "```bash",
     "cd site && npm ci && npm run dev    # http://localhost:5173",
     "npm run test                       # unit tests",
     "npm run build && npm run build:growth && npx playwright test   # end-to-end tests",
     "```", "",
     "## Using the data in a website", "",
     "The site publishes only the **web deploy set**: `build/parquet/` plus `analytes.json`, "
     "`interferents.json` and `stats.json`. `scripts/validate.py` fails the build if that set "
     "exceeds 900 MB (GitHub Pages sites may not exceed 1 GB) and warns from 500 MB.", "",
     "- **Engine.** Any Parquet reader works. This site uses hyparquet, a small JavaScript reader, "
     "because DuckDB-WASM is a download of about 8 MB before the first query; DuckDB-WASM remains "
     "a good choice for ad-hoc SQL over the same files. "
     "Parquet is columnar and zstd-compressed, so a query fetches only the columns and row groups "
     "it needs over HTTP range requests: a row count reads only the file footer, and opening one "
     "evidence row reads one row group of the detail file.",
     "- **Which file.** Overview and cross-analyte views: `slim_all.parquet`. An analyte page: "
     "`slim/<analyte_id>.parquet`. The row drawer or a row permalink: "
     "`detail/<analyte_id>.parquet` joined on `row_id`. `manifest.json` lists every file, so the "
     "site never hard-codes analyte ids.",
     "- **Facets.** Filter on `analyte_id`, `interferent_id`, `concept`, `direction`, "
     "`measurand_variant` (troponin I or T, an INR or a time in seconds) and the four appraisal fields. Never filter on the verbatim `Analyte` or "
     "`Interferent` text: the same cause is worded many different ways across papers, which is "
     "exactly what `interferent_synonyms.csv` resolves.",
     "- **Cross-analyte view.** `concept` is shared across analytes, so \"show every analyte "
     "affected by hemolysis\" is one query on `concept='hemolysis'`.",
     "- **Independent sources.** `source_id` is one key per article, whichever identifier a row carries; count its "
     "distinct values before you call a finding consistent. `also_listed_under` names the causes under which the same "
     "numbers of the same source stand in another table: possible repeats, not removed and not excluded from any count.",
     "- **Direction against sign.** `sign_conflict` is true where the stated direction and the sign of the percent change "
     "contradict each other. Neither is corrected; leave those rows out of anything that reads the sign or the direction, "
     "and say how many you left out.",
     "- **Search.** Match the user's words against `interferent_canonical`, "
     "`interferent_verbatim`, `platform`, `analyzer` and `sample_type` in `slim_all.parquet`; "
     "search the long verbatim text in `detail/` only for the analyte in view.",
     "- **Custom APS.** Each row carries `pct_change` (percent, signed) and the analyte's "
     "`aps_percent`, plus `exceeds_aps` precomputed for the selected APS. To honour a user-supplied "
     "APS, recompute `abs(pct_change) > user_aps` client-side. A row whose `pct_change` is null cannot be judged against any "
     "APS; do not substitute the `aps_verdict` string, which is the wording of the extraction and not a calculation. "
     "For an absolute APS, compare `abs(abs_change_std)` with it: that column holds the change in the analyte's reporting unit "
     "(`abs_unit_std`), converted where the conversion is exact; `abs_change` and `abs_unit` keep the value as read from the source.",
     f"- **Charts.** Only {plott:,} of {rows:,} rows ({plott*100//rows}%) carry a numeric effect "
     "size, because many sources report an effect only in words or only in absolute units. Use the "
     "`plottable` flag to decide whether to draw: render a chart from the plottable subset and show "
     "the remainder as an evidence list. Never treat a missing value as zero.",
     "- **Column names.** Parquet uses snake_case; `meta/data_dictionary.csv` gives the "
     "`parquet_column` of every source column.", "",
     "## Reference coverage", ""]
    rs = dict(con.execute("SELECT reference_status, count(*) FROM evidence GROUP BY 1").fetchall())
    R += ["| reference_status | Rows | Meaning |", "|---|---|---|",
     f"| `doi` | {rs.get('doi',0):,} | DOI present |",
     f"| `pmid` | {rs.get('pmid',0):,} | no DOI, PubMed ID present |",
     f"| `reference_only` | {rs.get('reference_only',0):,} | no DOI or PubMed ID, full bibliographic reference present |",
     f"| `citation_only` | {rs.get('citation_only',0):,} | author and year only |",
     f"| `unidentified` | {rs.get('unidentified',0):,} | none of the above; listed in `meta/known_gaps.csv` |",
     "", "Full-text PDFs are **not** distributed: they are publisher copyright. Every row instead "
     "carries a DOI, a PubMed ID or a full reference so the source can be retrieved at its "
     "publisher.", "",
     "## Data dictionary", "",
     "| # | Column | Parquet column | Type | Values |", "|---|---|---|---|---|"]
    for d in dd:
        R.append(f"| {d['position']} | {d['column']} | `{d.get('parquet_column', '')}` | {d['type']} | {d['values']} |")
    R += ["", "Full definitions: `meta/data_dictionary.csv`.", "",
     "## Conventions", "",
     "- Analyte naming follows the IFCC/IUPAC System-Component convention "
     "(`meta/analytes.csv` carries component, system, kind of property and unit); the verbatim "
     "spelling used by each paper is kept in `analyte_verbatim`.",
     "- `row_id` is `<analyte_id>.<table stem>.<NNNN>` and is permanent: a row keeps it when other rows are deleted "
     "or one of its cells is corrected, and the number of a removed row is never used again. The ledger is "
     "`meta/row_ids.csv`; it was first written from release 0.4.1, so every row that existed then has the id it had there.",
     "- `Significant-bias threshold` is the **source study's** own criterion. The database APS is "
     "separate and lives in `meta/analytes.csv`. Do not conflate them.",
     "- Direction is normalised to `up`, `down`, `none`, `not_reported`.",
     "- The database is English-only; source quotations are kept verbatim.", ""]
    open(os.path.join(root, "README.md"), "w", encoding="utf-8").write("\n".join(R) + "\n")
    con.close()
    return rows, tot_int

if __name__ == "__main__":
    HERE = os.path.dirname(os.path.abspath(__file__))
    ROOT = os.environ.get("CLED_ROOT") or os.path.dirname(HERE)
    # "distributed" = no local-only PDF library present in this checkout
    dist = not glob.glob(os.path.join(ROOT, "*", "fulltext_pdfs"))
    r, i = gen(ROOT, dist)
    print(f"docs written for {'distributed' if dist else 'local'} tree: {r} rows, {i} causes")
