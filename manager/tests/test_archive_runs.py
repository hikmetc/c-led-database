#!/usr/bin/env python3
"""Which archive runs the manager lists under Unfinished runs (server.archive_runs).
It works in a throwaway config and archive: the real ones are never read."""
import atexit, csv, glob, json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
WORK = tempfile.mkdtemp()
atexit.register(shutil.rmtree, WORK, True)
ARCHIVE = os.path.join(WORK, "archive")
os.environ["MANAGER_CONFIG_DIR"] = os.path.join(WORK, "config")
os.makedirs(os.environ["MANAGER_CONFIG_DIR"])
json.dump({"archive": ARCHIVE}, open(os.path.join(os.environ["MANAGER_CONFIG_DIR"], "config.json"), "w"))
sys.path.insert(0, os.path.join(HERE, ".."))
import server  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


csv.field_size_limit(10 ** 7)
src = sorted(glob.glob(os.path.join(REPO, "potassium_serum", "database", "*.csv")))[0]
rows = list(csv.reader(open(src, encoding="utf-8-sig", newline="")))[:3]


def run(name, stages, table=True):
    d = os.path.join(ARCHIVE, f"potassium__{name}", "2026-12-21_1000__APS-4")
    os.makedirs(os.path.join(d, "04_extraction"))
    json.dump({"run_id": f"potassium_{name}", "analyte": "Potassium", "interferent": name, "aps": {"percent": 4.0},
               "stages": {k: {"status": v} for k, v in stages.items()}}, open(os.path.join(d, "00_parameters.json"), "w"))
    if table:
        with open(os.path.join(d, "04_extraction", f"potassium_{name}_extraction_table.csv"), "w", encoding="utf-8", newline="") as fh:
            csv.writer(fh).writerows(rows)


done = {"screening": "completed", "download": "completed", "conversion": "completed", "extraction": "completed"}
run("finished", dict(done, report="completed"))
run("reportpending", dict(done, report="pending"))
run("extractionpending", dict(done, extraction="in progress", report="pending"))
run("notable", dict(done, extraction="pending", report="pending"), table=False)
nothing = {"screening": "completed", "download": "skipped", "conversion": "skipped", "extraction": "skipped"}
run("nothingfound", dict(nothing, report="completed"), table=False)
run("nothingyet", dict(nothing, report="pending"), table=False)
by = {r["run_id"]: r for r in server.archive_runs()}

ok(not by["potassium_finished"].get("unfinished") and not by["potassium_finished"].get("report_pending"), "a finished run is not unfinished")
ok(by["potassium_reportpending"].get("report_pending") and not by["potassium_reportpending"].get("unfinished"),
   "a run whose table is done but whose report is pending (a session stopped at a usage limit) is marked report_pending")
ok(by["potassium_extractionpending"].get("unfinished") and not by["potassium_extractionpending"].get("report_pending"),
   "a run whose extraction is still going on is unfinished, not report_pending")
ok(by["potassium_notable"]["status"] == "no_table", "a run without a table says so")
ok(by["potassium_nothingfound"]["status"] == "no_evidence", "a finished search without an eligible article is not an unfinished run")
ok(by["potassium_nothingyet"]["status"] == "no_table", "it is unfinished until its report is written")
print(f"archive runs: {n} checks passed")
