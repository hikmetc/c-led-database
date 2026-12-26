#!/usr/bin/env python3
"""Six research sessions at the same time (manager/server.py): each has its own run, its own tools
and its own scratch folder, and none can reach another one's. Everything happens in a throwaway
config and archive, with the stand-in for Claude Code.
With MANAGER_TEST_ARCHIVE_TOOL=<literature_archive.py> the archive's real tool is used."""
import atexit, csv, glob, json, os, shutil, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
WORK = os.path.realpath(tempfile.mkdtemp())
ARCHIVE, CONFIG = os.path.join(WORK, "the archive"), os.path.join(WORK, "config")
FAKE = os.path.join(HERE, "fake_claude.py")
os.environ.update(MANAGER_CONFIG_DIR=CONFIG, MANAGER_CLAUDE=FAKE)
os.makedirs(CONFIG)
json.dump({"archive": ARCHIVE}, open(os.path.join(CONFIG, "config.json"), "w"))
subprocess.run([sys.executable, os.path.join(HERE, "make_archive.py"), ROOT, ARCHIVE], check=True, capture_output=True)
TOOL = os.path.join(ARCHIVE, "_system", "tools", "literature_archive.py")
if os.environ.get("MANAGER_TEST_ARCHIVE_TOOL"):
    shutil.copy(os.environ["MANAGER_TEST_ARCHIVE_TOOL"], TOOL)
sys.path.insert(0, os.path.join(HERE, ".."))
import discovery as DV  # noqa: E402
import server  # noqa: E402

n = 0


def clean():
    for st in server.running_sessions():
        DV.end_process(st["pid"], st.get("pstart", ""))
    for st in server.research_sessions():
        server.forget_session(st)
    shutil.rmtree(WORK, True)


atexit.register(clean)


def ok(cond, what, info=""):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}\n{info}")


def refused(call, word):
    try:
        call()
    except server.Problem as e:
        return word in str(e)
    return False


server.online = lambda provider="claude": True
search = lambda name: {"op": "research", "analyte": "Potassium", "interferent": name, "aps": "%0.4", "model": "", "effort": ""}

# ten searches confirmed at the same moment, and three more that find no room
names = [f"cause {c} wait 6" for c in "abcdefghij"]
errors = []


def begin(name):
    try:
        server.apply_research(search(name))
    except server.Problem as e:
        errors.append(str(e))


threads = [threading.Thread(target=begin, args=(x,)) for x in names + ["late one", "late two", "late three"]]
for t in threads[:10]:
    t.start()
time.sleep(0.02)
for t in threads[10:]:
    t.start()
[t.join() for t in threads]
running = server.running_sessions()
ok(len(running) == 10 and len(errors) == 3 and all("the most at once" in e for e in errors), "never more than ten sessions run, however many are started at once", (len(running), errors))
view = server.research_view()
ok(view["running"] == 10 and view["limit"] == 10 and len(view["sessions"]) == 10, "all ten are shown")
real_ready, server.research_requirements = server.research_requirements, lambda body: (dict(server.research_ready(), firefox_polling=True, converter_ready=True), "", "claude", "claude")
eleventh = server.plan(search("one more"))
ok("waiting list" in eleventh["title"] and refused(lambda: server.plan({"op": "research", "continue_run": "x", "model": "", "effort": ""}), "the most at once"), "an eleventh search is offered a place on the waiting list", eleventh)
server.research_requirements = real_ready
st = running[0]
ok(refused(lambda: server.apply_research({"continue_run": st["run_id"]}), "working on this run"), "no second session on the run of a running one")
for key in ("id", "run_id", "run_dir", "scratch", "log", "pid"):
    ok(len({s[key] for s in running}) == 10, f"every session has its own {key}")
json.dump({"archive": ARCHIVE, "max_sessions": 11}, open(os.path.join(CONFIG, "config.json"), "w"))
ok(server.parallel_limit()[0] == 10, "the settings cannot raise the limit above ten")
json.dump({"archive": ARCHIVE}, open(os.path.join(CONFIG, "config.json"), "w"))

until = time.time() + 60
while server.running_sessions() and time.time() < until:
    time.sleep(0.3)
views = server.session_views()
ok(all(v["state"] == "done" for v in views), "all ten finish", [(v["state"], v["lines"][-2:]) for v in views])
for v in views:
    folder = os.path.join(ARCHIVE, v["run"]["folder"])
    d = json.load(open(os.path.join(folder, "00_parameters.json"), encoding="utf-8"))
    tables = glob.glob(os.path.join(folder, "04_extraction", "*.csv"))
    text = open(tables[0], encoding="utf-8").read()
    ok(d["interferent"] == v["interferent"] and v["run"]["run_id"] == d["run_id"] and len(tables) == 1, "a session's card, its run and its record belong together")
    ok(f"[{v['interferent']} 0]" in text and not any(f"[{x} " in text for x in names if x != v["interferent"]), "its table holds its own rows and no other session's")
    ok(v["interferent"] in "".join(v["lines"]) and not any(x in "".join(v["lines"]) for x in names if x != v["interferent"]), "its messages are its own")
ok({r["run_id"] for r in server.archive_runs() if "wait 6" in str(r.get("interferent"))} == {v["run"]["run_id"] for v in views}, "ten runs wait under New from archive")

# the count of the manager's own continuations is kept for each run
a, b = views[0]["run"]["run_id"], views[1]["run"]["run_id"]
server.auto_save({"run_id": a, "count": 3, "off": False}); server.auto_save({"run_id": b, "count": 1, "off": True})
ok(server.auto_record(a)["count"] == 3 and server.auto_record(b)["off"] and server.auto_record("other")["count"] == 0, "each run has its own count and its own switch")
json.dump({"run_id": "old", "count": 2, "off": False}, open(server.RESEARCH_AUTO, "w"))
ok(server.auto_record("old")["count"] == 2, "the record of an earlier version is read")

# continuing a run replaces its ended session and leaves the others
server.apply_research({"continue_run": a, "model": "", "effort": ""})
now = server.research_sessions()
ok(len(now) == 10 and sum(s["run_id"] == a for s in now) == 1 and next(s for s in now if s["run_id"] == a)["running"], "a continued run stays one card", [s["run_id"] for s in now])
while server.running_sessions():
    time.sleep(0.3)

# ten runs whose connection broke are all continued, not only the last one
started = []
real = server.apply_research
server.apply_research = lambda p: started.append(p.get("continue_run"))
server.session_ready = lambda model: True
for s in server.research_sessions():
    open(s["log"], "w").write(json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": "API Error: Can't reach the API server (ENOTFOUND)"}) + "\n")
    os.utime(s["log"], (time.time() - 3600,) * 2)
server.auto_step()
ok(sorted(started) == sorted(s["run_id"] for s in server.research_sessions()) and len(started) == 10, "after a broken connection the manager continues every run", started)
server.apply_research = real

# the one session of an earlier version is taken over with its state
sid = server.research_sessions()[0]
json.dump({"id": "20261201-101010", "pid": 999999, "pstart": "", "params": {"continue_run": b}, "model": "", "effort": "", "started": "2026-12-01T10:10:10+03:00", "log": sid["log"]}, open(server.RESEARCH_LEGACY, "w"))
ok(any(s["id"] == "20261201-101010" for s in server.research_sessions()) and not os.path.exists(server.RESEARCH_LEGACY), "the session of the earlier version appears in the list")
ok(server.session_run(server.research_session("20261201-101010"))[1]["run_id"] == b, "and is matched with its run")

# one that is still running, and that made its run folder itself, keeps its run to itself too
sleeper = subprocess.Popen(["sleep", "60"], start_new_session=True)
threading.Thread(target=sleeper.wait, daemon=True).start()       # this test is its parent: it must take note when it ends
own = "potassium__old-search/2026-12-02_1000__APS-0.4"
os.makedirs(os.path.join(ARCHIVE, own))
json.dump({"run_id": "old_1", "analyte": "Potassium", "interferent": "old search", "created": "2026-12-02T10:05:00+03:00", "stages": {}}, open(os.path.join(ARCHIVE, own, "00_parameters.json"), "w"))
json.dump({"id": "20261202-100000", "pid": sleeper.pid, "pstart": DV.proc_started(sleeper.pid), "params": {"analyte": "Potassium", "interferent": "old search", "aps": "%0.4"}, "model": "", "effort": "",
           "started": "2026-12-02T10:00:00+03:00", "log": sid["log"]}, open(server.RESEARCH_LEGACY, "w"))
ok([s["id"] for s in server.running_sessions()] == ["20261202-100000"], "a running session of the earlier version is taken over as running")
ok(refused(lambda: server.may_start({"continue_run": "old_1"}), "working on this run") and refused(lambda: server.may_start(search("Old Search")), "already searching"), "its run and its search are refused to another session")
server.apply_research_stop({"id": "20261202-100000"})
ok(server.research_session("20261202-100000")["stopped"] and not server.running_sessions(), "and it can be stopped")

# an older archive tool does not lock its files: one session only
text = open(TOOL, encoding="utf-8").read()
real_version = [l for l in text.splitlines() if l.startswith("VERSION")][0]
open(TOOL, "w", encoding="utf-8").write(text.replace(real_version, 'VERSION = "3.2.1"'))
limit, why = server.parallel_limit()
ok(limit == 1 and "3.3.0" in why, "with an older archive tool only one session runs at a time, and the section says why")
open(TOOL, "w", encoding="utf-8").write(text)

# what the sandbox and the guard let a session reach
one, other = (os.path.join(ARCHIVE, v["run"]["folder"]) for v in views[:2])
box = server.research_sandbox(ARCHIVE, "/x/mcp.json", one, "/private/tmp/eflm-led-x")
ok(box["sandbox"]["filesystem"]["allowWrite"][:2] == [one, "/private/tmp/eflm-led-x"] and ARCHIVE not in box["sandbox"]["filesystem"]["allowWrite"], "a session may write into its own run, not into the archive")
ok(box["sandbox"]["excludedCommands"] == [f'python3 "{server.ARCHIVE_GUARD}" "{ARCHIVE}" --run "{os.path.relpath(one, ARCHIVE)}" *'], "outside the sandbox it may call the archive tool for its own run only")
guard = lambda *a: subprocess.run([sys.executable, server.ARCHIVE_GUARD, ARCHIVE, "--run", os.path.relpath(one, ARCHIVE), *a], capture_output=True, text=True,
                                  env=dict(os.environ, TMPDIR="/private/tmp" if os.path.isdir("/private/tmp") else "/tmp"))     # this test's archive itself lies in the temporary folder
ok(guard("status", "--run-dir", os.path.relpath(one, ARCHIVE)).returncode == 0 and guard("status", "--run-dir", a).returncode == 0, "the guard passes the session's own run, by folder and by run_id", guard("status", "--run-dir", a).stderr)
probe = os.path.join(WORK, "probe"); shutil.copytree(os.path.join(ARCHIVE, "_system"), os.path.join(probe, "_system"))
open(os.path.join(probe, "_system", "tools", "literature_archive.py"), "w").write("import os; print(os.getcwd())")
shutil.copytree(one, os.path.join(probe, "a__b", "r"))
r = subprocess.run([sys.executable, server.ARCHIVE_GUARD, probe, "--run", "a__b/r", "status"], capture_output=True, text=True)
ok(r.stdout.strip() == os.path.join(probe, "a__b", "r"), "a relative path is read from the session's run folder", r.stderr)
for args in (("status", "--run-dir", os.path.relpath(other, ARCHIVE)), ("report", "--run-dir", b), ("init-run", "--analyte=x", "--interferent=y", "--aps-text=%1"),
             ("report", "--run-dir", a, "--summary-file", os.path.join(other, "00_parameters.json"))):
    r = guard(*args)
    ok(r.returncode != 0 and "refused" in r.stderr, f"the guard refuses {args[0]} for anything else", r.stderr)
if os.path.exists("/usr/bin/sandbox-exec"):
    HOME_ARCHIVE = tempfile.mkdtemp(prefix=".eflm-test-", dir=os.path.expanduser("~"))       # the sandbox always allows the temporary folders
    atexit.register(shutil.rmtree, HOME_ARCHIVE, True)
    for d in ("a__b/r1", "a__b/r2", "c__d/r1", "_system/queue"):
        os.makedirs(os.path.join(HOME_ARCHIVE, d))
    cmd = DV.google_cli_command(["/bin/sh", "-c", 'for f in "$@"; do touch "$f" 2>/dev/null && echo "$f"; done', "sh",
                                 *[os.path.join(HOME_ARCHIVE, x) for x in ("a__b/r1/ok", "INDEX.csv", "_system/queue/t", "a__b/r2/x", "c__d/r1/x", "a__b/x")]],
                                "gemini", [HOME_ARCHIVE], only_run=(HOME_ARCHIVE, os.path.join(HOME_ARCHIVE, "a__b/r1")))
    wrote = [os.path.relpath(x, HOME_ARCHIVE) for x in subprocess.run(cmd, capture_output=True, text=True).stdout.split("\n") if x]
    ok(wrote == ["a__b/r1/ok", "INDEX.csv", "_system/queue/t"], "a Gemini session can write into its own run, the queue and the index, into no other run", wrote)
print(f"ten sessions at once: {n} checks passed")
