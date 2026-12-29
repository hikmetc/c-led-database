#!/usr/bin/env python3
"""What keeps the evidence and the user's work safe: which tables are refused, what an import
undoes, what it says it would overwrite, damaged run folders, the two kinds of jobs, the waiting
list, undo, events and old logs. Everything happens in a throwaway clone, config and archive."""
import atexit, csv, glob, gzip, io, json, os, shutil, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, "..", ".."))
WORK = os.path.realpath(tempfile.mkdtemp())
atexit.register(shutil.rmtree, WORK, True)
REPO, ORIGIN, ARCHIVE, CONFIG = (os.path.join(WORK, x) for x in ("repo", "origin.git", "archive", "config"))
sh = lambda *a, cwd=None: subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True).stdout
os.makedirs(REPO)
# the files as they are now, committed or not, as the first commit of a repository of its own
names = [n for n in sh("git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", cwd=SRC).split("\0") if n and not n.startswith("site/") and os.path.isfile(os.path.join(SRC, n))]
for n in names:
    os.makedirs(os.path.dirname(os.path.join(REPO, n)), exist_ok=True)
    shutil.copy2(os.path.join(SRC, n), os.path.join(REPO, n))
sh("git", "init", "-q", "-b", "main", cwd=REPO)
for k, v in (("user.email", "test@example.org"), ("user.name", "test"), ("commit.gpgsign", "false")):
    sh("git", "config", k, v, cwd=REPO)
sh("git", "add", "-A", cwd=REPO)
sh("git", "commit", "-qm", "start", cwd=REPO)
sh("git", "clone", "-q", "--bare", REPO, ORIGIN)
sh("git", "remote", "add", "origin", ORIGIN, cwd=REPO)
sh("git", "fetch", "-q", "origin", cwd=REPO)
os.makedirs(CONFIG)
json.dump({"archive": ARCHIVE}, open(os.path.join(CONFIG, "config.json"), "w"))
os.environ.update(MANAGER_CONFIG_DIR=CONFIG, MANAGER_CLAUDE=os.path.join(HERE, "fake_claude.py"), MANAGER_NO_REVEAL="1")
sh(sys.executable, os.path.join(HERE, "make_archive.py"), REPO, ARCHIVE)
sys.path.insert(0, os.path.join(REPO, "manager"))
import autocontinue as AC  # noqa: E402
import server as M  # noqa: E402
IA, SC, TR = M.IA, M.SC, M.TR
n = 0


def ok(cond, what, info=""):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}\n{info}")


def problem(call):
    try:
        call()
    except (M.Problem, IA.Stop) as e:
        return str(e)
    return ""


hdr = M.header()
at = {c: i for i, c in enumerate(hdr)}
RUN = glob.glob(os.path.join(ARCHIVE, "potassium__testcause", "*"))[0]
TABLE = glob.glob(os.path.join(RUN, "04_extraction", "*.csv"))[0]
good = list(csv.reader(open(TABLE, encoding="utf-8", newline="")))


def write(rows, path=TABLE):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(rows)


def changed(row, column, value):
    rows = [list(r) for r in good]
    rows[row][at[column]] = value
    return rows


# --- which tables are refused
ok(not TR.table_problems(hdr, good[1:]), "a good table has no cell problem")
write(good[:2] + [good[2] + ["x"]] + good[3:])
t = problem(lambda: IA.read_table(TABLE, hdr))
ok("row 2 has 30 cells instead of 29" in t, "a row with one cell too many is refused, and named", t)
write(good[:3] + [good[3][:-1]] + good[4:])
ok("row 3 has 28 cells" in problem(lambda: IA.read_table(TABLE, hdr)), "...and one with a cell too few")
for column, value, bad in (("Direction of effect", "increase", True), ("Direction of effect", "↑", False), ("Study design appropriate?", "Partly", True),
                           ("Study design appropriate?", "partially appropriate", False), ("Percentage change (calculated)", "14,100 %", True),
                           ("Percentage change (calculated)", "14100", False), ("Percentage change (calculated)", "14,1", False)):
    found = TR.table_problems(hdr, changed(1, column, value)[1:])
    ok(bool(found) == bad and (not bad or found[0]["column"] == column), f"{column} = {value}: {'refused' if bad else 'accepted'}", str(found))
write(changed(2, "Study design appropriate?", "Partly"))
p = M.run_proposal(RUN)
ok([(x["row"], x["column"], x["value"]) for x in p["problems"]] == [(2, "Study design appropriate?", "Partly")] and "Partially appropriate" in p["problems"][0]["choices"],
   "a cell the build cannot read is shown with the values it may have", str(p["problems"]))
base = {"op": "import", "path": RUN, "analyte_folder": "potassium_serum", "interferent_key": "test_cause", "interferent_name": "Test cause", "concept": "test_cause"}
ok("cannot read" in problem(lambda: M.plan(dict(base))), "without a correction the run is not imported")
fix = [{"row": 2, "column": "Study design appropriate?", "value": "Partially appropriate"}]
ok("corrected cells" in "\n".join(M.plan(dict(base, corrections=fix))["lines"]), "...with the correction it is")
ok("needs none" in problem(lambda: IA.corrected_text(IA.read_table(TABLE, hdr)[0], hdr, [{"row": 1, "column": "Notes", "value": "x"}])), "no other cell can be changed this way")
write(good[:1])
r = {x["path"]: x for x in M.archive_runs()}[RUN]
ok(r["status"] == "no_evidence", "a table with a header and no rows means: searched, no evidence found", str(r))
write(good)
ok(M.aps_number("2,5") == 2.5 and M.aps_number(" 2.5 % ") == 2.5 and M.aps_number("") is None and "not a number" in problem(lambda: M.aps_number("abc")), "an APS may be written with a comma")

# --- damaged run folders
for name, text in {"null": "null", "list": "[1, 2]", "nulls": '{"run_id": "x", "aps": null, "scope": null, "stages": ["a"], "folder": null}', "odd": '{"aps": 5, "scope": "s", "stages": {"extraction": 3}}', "broken": "{"}.items():
    d = os.path.join(ARCHIVE, f"potassium__{name}", "2026-11-28_1000__APS-4")
    os.makedirs(os.path.join(d, "04_extraction"))
    open(os.path.join(d, "00_parameters.json"), "w").write(text)
    write(good, os.path.join(d, "04_extraction", f"potassium_{name}_extraction_table.csv"))
runs = {x["topic"]: x for x in M.archive_runs()}
ok(all(runs.get(f"potassium__{k}", {}).get("status") == "new" for k in ("null", "list", "nulls", "odd", "broken")), "a run whose record is damaged is still listed", str({k: v["status"] for k, v in runs.items()}))
keep = M.fulltext_counts
M.fulltext_counts = lambda d: 1 / 0 if "potassium__null" in d else keep(d)
runs = {x["topic"]: x for x in M.archive_runs()}
ok(runs["potassium__null"]["status"] == "unreadable" and runs["potassium__list"]["status"] == "new", "one run that cannot be read does not hide the others")
M.fulltext_counts = keep
ok(M.find_archive_run("nothing") == (None, None), "looking for a run survives damaged records")
for name in ("null", "list", "nulls", "odd", "broken"):
    shutil.rmtree(os.path.join(ARCHIVE, f"potassium__{name}"))

# --- jobs: a session operation does not wait for a repository operation
gate = threading.Event()
M.APPLY.update(edit_analyte=lambda p: (M.log("repository"), gate.wait(20)), research=lambda p: M.log("session"))
a = M.start(M.new_plan("edit_analyte", {}, "t", [])["token"])["job"]
ok("still running" in problem(lambda: M.plan({"op": "delete_table", "analyte": "ph_blood", "file": "x"})), "a second change of the repository has to wait")
b = M.start(M.new_plan("research", {}, "t", [])["token"])["job"]
for _ in range(50):
    if M.SESSION_JOB["status"] != "running":
        break
    time.sleep(0.05)
ok(a != b and M.SESSION_JOB["status"] == "done" and M.JOB["status"] == "running" and M.SESSION_JOB["log"] == ["session"] and M.JOB["log"] == ["repository"], "a session starts meanwhile, with a log of its own")
gate.set()
for _ in range(50):
    if M.JOB["status"] != "running":
        break
    time.sleep(0.05)
ok(M.JOB["status"] == "done", "the repository operation ends")
M.APPLY.update(edit_analyte=M.apply_edit_analyte, research=M.apply_research)

# --- undo touches only what the operation changed
other = os.path.join(REPO, "README.md.mine")
def failing():
    open(os.path.join(REPO, "meta", "rejected_rows.csv"), "a").write("x")
    own = {"meta/rejected_rows.csv"}
    open(other, "w").write("somebody else's file")
    return own
real_build = M.build_and_check
M.build_and_check = lambda: None
t = problem(lambda: M.transaction(failing, "test"))
ok("A file changed while" in t and os.path.exists(other) and IA.changed_files() == ["README.md.mine"], "a file somebody else wrote meanwhile is neither committed nor removed", t + str(IA.changed_files()))
os.remove(other)
# the importer's own undo, with a build that fails and a file that appears while it runs
shutil.copy(os.path.join(REPO, "scripts", "build_all.py"), os.path.join(WORK, "build_all.py"))
open(os.path.join(REPO, "scripts", "build_all.py"), "w").write(f"import sys\nopen({other!r}, 'w').write('x')\nsys.exit(1)\n")
sh("git", "commit", "-qam", "a build that fails", cwd=REPO)
x = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "import_archive.py"), *M.importer_args(base), "--commit-only"], cwd=REPO, capture_output=True, text=True)
ok(x.returncode == 1 and IA.changed_files() == ["README.md.mine"] and "Left as they are" in x.stdout, "a failed import undoes its own files and leaves the others", x.stdout[-600:] + x.stderr[-300:] + str(IA.changed_files()))
os.remove(other)
sh("git", "reset", "-q", "--hard", "HEAD~1", cwd=REPO)

# --- importing a run again: what was done by hand is named, earlier rejections are offered again
def do_import(**k):
    b = dict(base, **k)
    src = subprocess.run([sys.executable, os.path.join(REPO, "scripts", "import_archive.py"), *M.importer_args(b), "--write-only", *(["--allow-duplicate-cause"] if False else [])], cwd=REPO, capture_output=True, text=True)
    ok(src.returncode == 0 and "WRITTEN" in src.stdout, "the run is written", src.stdout[-500:] + src.stderr[-500:])
do_import()
dest = os.path.join(REPO, "potassium_serum", "database", os.path.basename(TABLE))
M.commit("Add evidence: potassium_serum / Test cause (5 rows)")
rows = M.read_table_file(dest)[0]
rows[1][at["Notes"]] = "corrected by hand"
gone = rows.pop(4)
M.write_table_file(dest, rows)
SC.archive_rejected(REPO, hdr, [{"source_file": f"potassium_serum/database/{os.path.basename(TABLE)}", "original_row": 4, "criteria": "other", "reason": "not this analyte", "decided": "manual", "date": "2026-12-01", "values": dict(zip(hdr, gone))}])
M.commit("Correct 1 row, reject 1")
known = {k: v for k, v in base.items() if k in ("path", "analyte_folder", "interferent_key")}
write(good + [[*good[1][:at["Notes"]], "a new row", *good[1][at["Notes"] + 1:]]])
p = M.plan(dict(known, op="import"))
text = "\n".join(p["lines"] + p["warnings"])
ok("1 row you corrected or added" in text and '"corrected by hand" would become' in text and "1 row that was taken out" in text, "the plan says what would be overwritten and what would come back", text)
r = M.screening(dict(known, kind="run"))
ok([x["row"] for x in r["rows"] if x.get("earlier")] == [4] and next(x for x in r["rows"] if x.get("earlier"))["earlier"]["reason"] == "not this analyte", "a row rejected earlier is pointed out with the earlier decision")
p = M.plan(dict(known, op="import", rejects=[{"row": 4, "criteria": "other", "reason": "not this analyte", "decided": "manual"}]))
ok(not any("taken out" in w for w in p["warnings"]), "...and rejected again, it does not come back")
before = open(os.path.join(REPO, "meta", "rejected_rows.csv"), encoding="utf-8").read()
SC.archive_rejected(REPO, hdr, [{"source_file": f"potassium_serum/database/{os.path.basename(TABLE)}", "original_row": 4, "criteria": "other", "reason": "again", "decided": "manual", "date": "2026-12-02", "values": dict(zip(hdr, gone))}])
ok(open(os.path.join(REPO, "meta", "rejected_rows.csv"), encoding="utf-8").read() == before, "the same rejection is recorded once")

# --- undo the last change, bring it back
job = {"log": []}
M._worker.job = job
M.rebuilt_as_committed = lambda: None
head = M.git("rev-parse", "HEAD").strip()
ok("Correct 1 row" in "\n".join(M.plan({"op": "undo_last"})["lines"]), "the plan names the change that is undone")
M.apply_undo_last({})
b = M.backups()
ok(M.git("rev-parse", "HEAD").strip() != head and len(b) == 1 and b[0]["fits"] and "Correct 1 row" in b[0]["commits"][0], "the last change is undone and kept", str(b))
M.plan({"op": "restore_backup", "ref": b[0]["ref"]})
M.apply_restore_backup({"ref": b[0]["ref"]})
ok(M.git("rev-parse", "HEAD").strip() == head and not M.backups(), "...and can be brought back")
M.apply_discard({})
ok(M.backups()[0]["commits"] and M.git("rev-parse", "HEAD") == M.git("rev-parse", "origin/main"), "discarded changes are kept as well")
ok("no unpublished change" in problem(lambda: M.plan({"op": "undo_last"})), "a published change is not undone")
sh("git", "commit", "-q", "--allow-empty", "-m", "something else", cwd=REPO)
ok(not M.backups()[0]["fits"] and "changed or published since" in problem(lambda: M.plan({"op": "restore_backup", "ref": M.backups()[0]["ref"]})), "changes that no longer fit are not forced")
sh("git", "reset", "-q", "--hard", "origin/main", cwd=REPO)

# --- several runs at once
write(good)
second = os.path.join(ARCHIVE, "potassium__othercause", "2026-11-29_1000__APS-0.4")
os.makedirs(os.path.join(second, "04_extraction"))
json.dump({"run_id": "potassium_othercause", "analyte": "Potassium", "interferent": "other cause", "aps": {"percent": 0.4}, "stages": {}}, open(os.path.join(second, "00_parameters.json"), "w"))
rows = [list(r) for r in good[:3]]
for r in rows[1:]:
    r[at["Baseline analyte concentration"]] += " (second)"
write(rows, os.path.join(second, "04_extraction", "potassium_othercause_20261129-1000_APS0.4_extraction_table.csv"))
c = M.import_candidates()
ok({x["interferent"] for x in c["runs"]} == {"test cause", "other cause"} and any("not in the database" in x["why"] for x in c["single"]), "the runs that can go together are found, the others say why not", json.dumps(c)[:900])
ok([M.english_name(x) for x in ("sickle cell hemoglobin (HbS)", "pH of the sample", "Biotin")] == ["Sickle cell hemoglobin (HbS)", "pH of the sample", "Biotin"], "proposed names keep the capitals of the run")
real_ledger, real_stem = M.rowids_load, "k.potassium_othercause_20261129-1000_APS0.4_extraction_table."
M.rowids_load = lambda: {real_stem: [{"status": "retired", "retired": "2026-12-24"}]}
d = M.import_candidates()
ok({x["interferent"] for x in d["runs"]} == {"test cause"} and any("deleted from the database on 2026-12-24" in x["why"] for x in d["single"]), "a run whose table was deleted is not brought back with the others", json.dumps(d)[:900])
M.rowids_load = real_ledger
p = M.plan({"op": "import_many", "runs": c["runs"]})
ok("Import 2 runs" in p["title"], "one plan for both")
M.apply_import_many(M.PLANS[p["token"]]["params"])
ok(M.git("log", "-1", "--format=%s").startswith("Add evidence: 2 runs") and not IA.changed_files() and M.git("rev-list", "--count", "origin/main..HEAD").strip() == "1", "both are one commit")
sh("git", "reset", "-q", "--hard", "origin/main", cwd=REPO)
bad = [dict(x) for x in M.PLANS.get(p["token"], {"params": {"runs": []}})["params"]["runs"]]
write([good[0], good[1] + ["x"]], glob.glob(os.path.join(second, "04_extraction", "*.csv"))[0])
bad = [dict(x, _source=M.source_print(x["path"])) for x in bad]
t = problem(lambda: M.apply_import_many({"runs": bad}))
ok("none of them was" in t and not IA.changed_files() and M.git("rev-parse", "HEAD") == M.git("rev-parse", "origin/main"), "if one fails, none is imported", t)
M.build_and_check = real_build

# --- the waiting list, and errors nobody waits for
M.online = lambda provider="claude": True
started = []
M.apply_research = lambda q: started.append(q["interferent"]) if q["interferent"] != "bad" else 1 / 0
M.apply_research_many({"searches": [{"analyte": "Potassium", "interferent": k, "aps": "%1"} for k in ("one", "bad", "two")]})
ok(started == ["one", "two"] and [x["interferent"] for x in M.queue_view()] == ["bad"] and "ZeroDivisionError" in M.queue_view()[0]["error"], "a search that cannot start stays on the list with its error; the others go ahead", str(M.queue_view()))
ok("starting Potassium" in open(M.MANAGER_LOG).read(), "the error is in the manager's log")
ok(M.queue_step() == 0, "it is not tried again at once")
M.RETRY_AT.clear()
M.parallel_limit = lambda: (0, "")
ok(M.queue_step() == 0 and len(M.queue_load()) == 1, "without room nothing starts")
M.queue_remove(M.queue_load()[0]["id"])
ok(not M.queue_load(), "a search can be taken off the list")

# --- counting the manager's own tries
M.parallel_limit = lambda: (10, "")
M.BACKGROUND.clear()
ended = {"id": "s1", "running": False, "params": {"analyte": "Potassium", "interferent": "x"}, "model": "", "started": "2026-12-01T00:00:00"}
view = {"id": "s1", "state": "failed", "auto": {"action": "continue", "text": "t"}, "run": {"run_id": "r1"}, "ended_minutes": 5, "at_limit": False, "started": "2026-12-01T00:00:00"}
M.research_sessions, M.session_view, M.may_start = lambda: [ended], lambda st: dict(view), lambda p, room=True: []
calls = []
def fails(q):
    calls.append(q)
    raise M.Problem("no room on the disk")
M.apply_research = fails
M.auto_step()
ok(len(calls) == 1 and M.auto_record("r1")["count"] == 0 and "no room on the disk" in str(M.BACKGROUND), "a session that could not be started is not counted, and the reason is shown", str(M.BACKGROUND))
M.auto_step()
ok(len(calls) == 1, "...and is not tried again for some minutes")
M.RETRY_AT.clear()
M.apply_research = calls.append
view["at_limit"] = True
M.auto_step()
ok(len(calls) == 2 and M.auto_record("r1")["count"] == 0 and not any("r1" in k for k in M.BACKGROUND), "going on after the plan's window reset does not count as a try")
view["at_limit"] = False
M.auto_step()
ok(M.auto_record("r1")["count"] == 1, "any other continuation does")

# --- what the user is told
M.EVENTS.clear()
v = dict(view, id="s9", state="running", auto={}, analyte="Potassium", interferent="x", started="9999")
M.watch_views([v])
M.watch_views([dict(v, state="failed", auto={"action": "wait"})])
ok(not M.EVENTS, "a run the manager goes on with by itself is no event")
M.watch_views([dict(v, state="failed", auto={"action": "needs_user", "text": "Sign in"})])
M.watch_views([dict(v, state="failed", auto={"action": "needs_user", "text": "Sign in"})])
ok(len(M.EVENTS) == 1 and M.EVENTS[0]["needs"] and M.session_counts()["needs_you"] == 1, "a run that needs the user is one event, and a badge")
M.watch_views([dict(v, state="done", auto={"action": "done"})])
ok(len(M.EVENTS) == 2 and "finished" in M.EVENTS[1]["title"] and M.session_counts()["needs_you"] == 0, "a finished run is one too")

# --- the website build after a publish
M.shutil.which = lambda x: "/usr/bin/true"
answers = []
real_sh = M.sh
def fake_gh(cmd, **k):
    if cmd[0] != "gh":
        return real_sh(cmd, **k)
    a = answers.pop(0)
    if isinstance(a, Exception):
        raise a
    return subprocess.CompletedProcess(cmd, 0, json.dumps(a), "")
M.sh = fake_gh
run = lambda s, c=None: [{"headSha": "abc", "status": s, "conclusion": c, "url": "u"}]
answers[:] = [subprocess.TimeoutExpired("gh", 30), [], run("in_progress"), run("completed", "success")]
M.follow_website("abc", every=0)
ok(M.WEBSITE["state"] == "done", "the build is followed to its end, also when gh once does not answer", str(M.WEBSITE))
answers[:] = [run("completed", "failure")]
M.follow_website("abc", every=0)
ok(M.WEBSITE["state"] == "failed" and M.EVENTS[-1]["needs"], "a failed build is said")
M.sh = real_sh

# --- the program changed on disk
ok(M.program_print() == M.PROGRAM, "the program is the one that was started")
open(os.path.join(REPO, "manager", "ui", "app.js"), "a").write("\n")
ok(M.program_print() != M.PROGRAM, "a changed program file is noticed")

# --- old logs
folder = os.path.join(WORK, "logs")
os.makedirs(folder)
text = b'{"type":"assistant"}\n' * 50000
for name, age in (("old", 10), ("new", 0)):
    open(os.path.join(folder, f"{name}.jsonl"), "wb").write(text)
    os.utime(os.path.join(folder, f"{name}.jsonl"), (time.time() - age * 86400,) * 2)
M.research_sessions = lambda: []
ok(M.compress_logs(folder) == 1 and sorted(os.listdir(folder)) == ["new.jsonl", "old.jsonl.gz"] and gzip.open(os.path.join(folder, "old.jsonl.gz")).read() == text, "an old log is compressed and complete; a recent one stays")
M.research_sessions = lambda: [{"log": os.path.join(folder, "new.jsonl")}]
os.utime(os.path.join(folder, "new.jsonl"), (0, 0))
ok(M.compress_logs(folder) == 0, "the log of a session in the list is left alone")

# --- DOI and retraction questions
class Answer(io.BytesIO):
    pass
asked = []
def fake_open(req, timeout=0):
    url = req if isinstance(req, str) else req.full_url
    asked.append(url)
    if "down" in url:
        raise OSError("no connection")
    if "doi.org/api" in url:
        if "missing" in url:
            raise SC.urllib.error.HTTPError(url, 404, "x", {}, None)
        return Answer(b'{"responseCode": 1}')
    return Answer(json.dumps({"message": {"items": [{"DOI": "10.1/A", "updated-by": [{"type": "retraction"}]}, {"DOI": "10.1/b"}]}}).encode())
SC.urllib.request.urlopen = fake_open
SC.time.sleep = lambda s: None
cache = os.path.join(WORK, "doi.json")
json.dump({"10.1/known": True, "10.1/missing-old": False}, open(cache, "w"))
ok(SC.check_dois(["10.1/known", "10.1/missing-old", "10.1/x"], cache) == {"10.1/known": True, "10.1/missing-old": False, "10.1/x": True} and len(asked) == 2, "an unknown DOI of an old cache is asked again, a known one is not")
asked.clear()
SC.check_dois(["10.1/missing-old"], cache)
ok(not asked, "...and then remembered for a week")
r = SC.check_dois([f"10.1/down{i}" for i in range(200)], cache)
ok(len(asked) < 30 and set(r.values()) == {None}, "without an answer the rest is not asked", str(len(asked)))
asked.clear()
r = SC.check_retractions(["10.1/a", "10.1/b", "10.1/c"], os.path.join(WORK, "ret.json"))
ok(r == {"10.1/a": True, "10.1/b": False, "10.1/c": None} and len(asked) == 1, "retractions are asked in one request; an article Crossref does not know stays unknown", str(r))
asked.clear()
ok(set(SC.check_retractions([f"10.1/down{i}" for i in range(400)]).values()) == {None} and len(asked) == 3, "three requests without an answer end the check")

# --- finding a row, the content report
f = sorted(IA.load_registry().TABLE_MAP["ph_blood"])[0]
ids = M.table("ph_blood", f)["row_ids"]
ok(M.find_row(ids[-1]) == {"analyte": "ph_blood", "file": f, "row": len(ids)} and "not in the database" in problem(lambda: M.find_row("ph.nothing.0001")), "a row is found by its id")
os.makedirs(os.path.join(REPO, "build"), exist_ok=True)
with open(os.path.join(REPO, "build", "content_report.csv"), "w", newline="") as fh:
    csv.writer(fh).writerows([["check", "row_id", "table", "row", "detail"], ["sign_vs_direction", ids[0], f"ph_blood/database/{f}", 2, "d"]])
r = M.content_report("sign_vs_direction")
ok(r["checks"][0]["n"] == 1 and r["rows"][0]["row"] == 1 and r["rows"][0]["file"] == f, "the content report points to the row")

# --- a table of which every row is rejected goes, its rows are archived
folder, small = min(((a, t) for a, m in IA.load_registry().TABLE_MAP.items() if len(m) > 1 for t in m), key=lambda x: len(M.table(*x)["row_ids"]))
M.commit("before") if IA.changed_files() else None
M.build_and_check = lambda: None
rows = M.read_table_file(M.table_path(folder, small))[0]
body = {"op": "reject_rows", "analyte": folder, "file": small, "rejects": [{"row": i, "criteria": "10 out_of_scope", "reason": "a true change", "decided": "manual"} for i in range(1, len(rows))]}
p = M.plan(dict(body))
ok("the table is removed" in "\n".join(p["lines"]), "the plan says that the table goes when no row is left", "\n".join(p["lines"]))
M.apply_reject_rows(body)
kept = [r for r in csv.DictReader(open(os.path.join(REPO, "meta", "rejected_rows.csv"), encoding="utf-8", newline="")) if r["source_file"] == f"{folder}/database/{small}" and r["reason"] == "a true change"]
ok(not os.path.exists(os.path.join(REPO, folder, "database", small)) and small not in IA.load_registry().TABLE_MAP[folder] and len(kept) == len(rows) - 1 and not IA.changed_files(),
   "a table without a row left is removed from the registry too, and every row of it is archived")
M.build_and_check = real_build
print(f"safety checks: all {n} passed")
