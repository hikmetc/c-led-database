#!/usr/bin/env python3
"""What the manager does when an operation goes wrong half-way: a commit that fails after the
files were staged, a file that changes between plan and apply, the back end killed in the
middle, and the app quitting while an operation runs. Started by run.sh in the throwaway clone:
  test_recovery.py <repo> <config dir>
It talks to the back end over HTTP, as the interface does."""
import json, os, re, signal, subprocess, sys, time, urllib.error, urllib.request

REPO, CONFIG = sys.argv[1], sys.argv[2]
n = 0
proc = None
base = token = ""


def ok(cond, what):
    global n
    n += 1
    if not cond:
        stop()
        sys.exit(f"FAILED: {what}")
    print(f"  ok {n:2d}  {what}")


def start(**env):
    global proc, base, token
    log = open(os.path.join(CONFIG, "recovery-server.log"), "w")
    proc = subprocess.Popen([sys.executable, "-u", os.path.join(REPO, "manager", "server.py")], cwd=REPO, stdout=subprocess.PIPE,
                            stderr=log, text=True, env=dict(os.environ, MANAGER_CONFIG_DIR=CONFIG, MANAGER_NO_REVEAL="1", **env))
    line = proc.stdout.readline()
    m = re.match(r"URL (http://127\.0\.0\.1:\d+)/#t=(\S+)", line)
    if not m:
        sys.exit(f"the back end did not start: {line!r}")
    base, token = m.group(1), m.group(2)


def stop():
    if proc and proc.poll() is None:
        proc.kill()
        proc.wait()


def call(path, body=None, auth=True):
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-Token": token} if auth else {})
    try:
        return 200, json.load(urllib.request.urlopen(req, timeout=120))
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def git(*a):
    return subprocess.run(["git", *a], cwd=REPO, capture_output=True, text=True).stdout


def dirty():
    """Files that really differ from the last commit, as the manager counts them: the build writes
    its generated CSVs with CRLF, which git status lists although their content is the same."""
    names = git("diff", "--name-only", "HEAD").split() + ["?? " + f for f in git("ls-files", "--others", "--exclude-standard").splitlines()]
    return "\n".join(names)


def edit(note):
    """Plan a small registry edit; returns the plan token."""
    code, plan = call("/api/plan", {"op": "edit_analyte", "analyte": "ph_blood", "aps_note": note})
    assert code == 200, plan
    return plan["token"]


def finish():
    while True:
        job = call("/api/job")[1]
        if job["status"] != "running":
            return job
        time.sleep(0.5)


import glob


class _Journal:                      # the journal is named after the repository; there is one in this test's config
    def __fspath__(self):
        return (glob.glob(os.path.join(CONFIG, "journal-*.json")) or [os.path.join(CONFIG, "journal-none.json")])[0]


journal = _Journal()
head0 = git("rev-parse", "HEAD").strip()
assert not dirty(), "the test needs a clean clone"

# --- 1. the commit fails after everything was staged
start(MANAGER_TEST_FAIL_COMMIT="1")
ok(call("/api/state", auth=False)[0] == 403 and call("/api/job", auth=False)[0] == 403, "without the token the back end answers nothing")
call("/api/apply", {"token": edit("recovery test one")})
job = finish()
text = "\n".join(job["log"])
ok(job["status"] == "failed" and "the commit failed" in text and "Restored. Nothing was changed." in text, "a commit that fails after staging reports the failure and a restore")
ok(not dirty() and git("rev-parse", "HEAD").strip() == head0 and not git("diff", "--cached", "--name-only").strip() and not os.path.exists(journal),
   "after it the repository is exactly at the last commit: nothing staged, nothing changed, no journal left")
stop()

# --- 2. a file changes between the plan and its confirmation
start()
t = edit("recovery test two")
stray = os.path.join(REPO, "stray-note.txt")
open(stray, "w").write("made by something else while the review sheet was open\n")
call("/api/apply", {"token": t})
job = finish()
ok(job["status"] == "failed" and "changed since this plan was made" in "\n".join(job["log"]) and "stray-note.txt" in "\n".join(job["log"]),
   "a change that appears between plan and confirmation stops the operation before it starts")
ok(os.path.exists(stray) and git("rev-parse", "HEAD").strip() == head0 and dirty() == "?? stray-note.txt", "the foreign file is neither committed nor deleted")
os.remove(stray)
t = edit("recovery test two b")
git("commit", "-q", "--allow-empty", "-m", "made in a terminal while the review sheet was open")
code, err = call("/api/apply", {"token": t})
ok(code == 400 and "moved to another commit" in err["error"], "a plan made on another commit is refused: its rows may no longer be the ones reviewed")
git("reset", "-q", "--hard", head0)
git("checkout", "-q", "-b", "side-branch")
code, err = call("/api/plan", {"op": "publish"})
ok(code == 400 and "not on main" in err["error"], "publishing is refused on a branch other than main")
git("checkout", "-q", "main")
git("branch", "-q", "-D", "side-branch")
stop()

# --- 3. the back end is killed in the middle of an operation
start(MANAGER_TEST_SLOW_BUILD="60")
call("/api/apply", {"token": edit("recovery test three")})
for _ in range(40):
    if dirty():
        break
    time.sleep(0.25)
ok(bool(dirty()) and os.path.exists(journal), "while an operation runs, a journal says so")
proc.send_signal(signal.SIGKILL)
proc.wait()
ok(bool(dirty()), "killed half-way, the repository is left with the half-made change")
start()
state = call("/api/state")[1]
ok(state.get("interrupted") and "scripts/registry.py" in state["interrupted"]["files"] and "ph_blood" in state["interrupted"]["title"],
   "at the next start the interrupted operation and the files it left are reported")
code, err = call("/api/plan", {"op": "edit_analyte", "analyte": "ph_blood", "aps_note": "another"})
ok(code == 400 and "interrupted" in err["error"] and "Restore" in err["error"], "nothing else can be changed until it is restored, and the message says how")
code, plan = call("/api/plan", {"op": "recover"})
ok(code == 200 and any("scripts/registry.py" in l for l in plan["lines"]) and plan["warnings"], "the restore plan lists the files and warns that own edits to them are lost")
call("/api/apply", {"token": plan["token"]})
job = finish()
ok(job["status"] == "done" and not dirty() and git("rev-parse", "HEAD").strip() == head0 and not os.path.exists(journal), "restoring puts the repository back to the last commit")
ok(call("/api/state")[1].get("interrupted") is None and call("/api/plan", {"op": "recover"})[0] == 400, "afterwards nothing is reported as interrupted")
stop()

# --- 4. the app quits while an operation runs: the operation is finished first
start(MANAGER_TEST_SLOW_BUILD="3")
call("/api/apply", {"token": edit("recovery test four")})
time.sleep(1)
proc.send_signal(signal.SIGTERM)
time.sleep(1.5)
ok(proc.poll() is None, "asked to quit in the middle of an operation, the back end keeps working")
try:
    proc.wait(timeout=240)
except subprocess.TimeoutExpired:
    ok(False, "the back end ends by itself when the operation is done")
ok(not dirty() and not os.path.exists(journal) and git("log", "-1", "--format=%s").startswith("Change analyte ph_blood") and git("rev-parse", "HEAD~1").strip() == head0,
   "it ended by itself with the operation complete: one new commit, a clean repository")
start()
proc.send_signal(signal.SIGTERM)
try:
    proc.wait(timeout=10)
    idle = True
except subprocess.TimeoutExpired:
    idle = False
ok(idle, "with no operation running, quitting ends the back end at once")

# --- 5. the default APS of an analyte as an absolute value, and back to a percentage
import sqlite3
start()
code, err = call("/api/plan", {"op": "edit_analyte", "analyte": "ph_blood", "aps_kind": "absolute", "aps_absolute": "0", "unit": "pH unit"})
ok(code == 400 and "greater than 0" in err["error"], "an absolute APS must be greater than 0")
code, err = call("/api/plan", {"op": "edit_analyte", "analyte": "ph_blood", "aps_kind": "absolute", "aps_absolute": "0.03", "unit": "furlong"})
ok(code == 400 and "No unit is recognised" in err["error"], "an absolute APS needs a reporting unit the build can read")
code, plan = call("/api/plan", {"op": "edit_analyte", "analyte": "ph_blood", "aps_kind": "absolute", "aps_absolute": "0,03", "aps_absolute_unit": "pH"})
ok(code == 200 and any("0.03 pH" in l for l in plan["lines"]) and any("absolute change" in w for w in plan["warnings"]),
   "the plan names the new default APS and says how rows are judged under it")
call("/api/apply", {"token": plan["token"]})
job = finish()
reg = open(os.path.join(REPO, "scripts", "registry.py"), encoding="utf-8").read()
rec = next(a for a in json.load(open(os.path.join(REPO, "meta", "analytes.json"), encoding="utf-8")) if a["analyte_folder"] == "ph_blood")
con = sqlite3.connect(os.path.join(REPO, "build", "cled.sqlite"))
judged, exceed = con.execute("select sum(exceeds_aps is not null), sum(exceeds_aps = 1) from evidence where analyte_folder = 'ph_blood'").fetchone()
want = con.execute("select count(*), sum(abs(abs_change_std) > 0.03) from evidence where analyte_folder = 'ph_blood' and abs_unit_std = 'pH'").fetchone()
con.close()
ok(job["status"] == "done" and "aps_absolute=0.03, aps_absolute_unit=\"pH\"" in reg and rec["aps_kind"] == "absolute" and rec["aps_absolute"] == 0.03 and rec["aps_absolute_unit"] == "pH",
   "the registry and the analyte record carry the absolute default")
ok((judged, exceed) == tuple(want) and judged > 0 and exceed > 0, f"every pH row is judged by its absolute change in pH ({exceed} of {judged} exceed), the others not at all")
code, listing = call("/api/database")
shown = next((a for a in listing if a["folder"] == "ph_blood"), None) if code == 200 else None
ok(shown is not None and shown["aps_text"] == "0.03 pH" and shown["aps_kind"] == "absolute", "the manager shows the absolute default")
ok("default APS -> 0.03 pH" in git("log", "-1", "--format=%s"), "the commit says what the default APS became")
code, plan = call("/api/plan", {"op": "edit_analyte", "analyte": "ph_blood", "aps_kind": "percent"})
ok(code == 200 and any("0.03 pH" in l and "1.5 %" in l for l in plan["lines"]), "going back to a percentage is planned with both values named")
call("/api/apply", {"token": plan["token"]})
job = finish()
reg = open(os.path.join(REPO, "scripts", "registry.py"), encoding="utf-8").read()
rec = next(a for a in json.load(open(os.path.join(REPO, "meta", "analytes.json"), encoding="utf-8")) if a["analyte_folder"] == "ph_blood")
ok(job["status"] == "done" and "aps_absolute" not in reg and rec["aps_kind"] == "percent" and not dirty() and "default APS -> 1.5 %" in git("log", "-1", "--format=%s"),
   "back at a percentage, the registry holds no absolute value and the commit says so")
stop()
print(f"recovery checks: all {n} passed")
