#!/usr/bin/env python3
"""Trying the missing full texts of a run again (op "refetch") and continuing the run afterwards.
Everything happens in a throwaway config and archive; no session is started."""
import atexit, json, os, shutil, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = tempfile.mkdtemp()
atexit.register(shutil.rmtree, WORK, True)
ARCHIVE, CONFIG = os.path.join(WORK, "archive"), os.path.join(WORK, "config")
os.environ.update(MANAGER_CONFIG_DIR=CONFIG, MANAGER_CLAUDE=os.path.join(HERE, "fake_claude.py"))
os.makedirs(os.path.join(ARCHIVE, "_system", "tools")); os.makedirs(CONFIG)
json.dump({"archive": ARCHIVE}, open(os.path.join(CONFIG, "config.json"), "w"))
# a stand-in for the archive tool: "status" answers what the test wrote, "retry" notes the call
open(os.path.join(ARCHIVE, "_system", "tools", "literature_archive.py"), "w").write("""import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
if "retry" in sys.argv:
    open(os.path.join(here, "calls"), "a").write(" ".join(sys.argv[3:]) + "\\n")
    print(json.dumps({"ok": True, "articles": 2, "attempt": 2}))
else:
    print(open(os.path.join(here, "status.json")).read())
""")
sys.path.insert(0, os.path.join(HERE, ".."))
import autocontinue as AC  # noqa: E402
import server  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


def status(**k):
    json.dump(dict({"status": "report ready", "queued": False, "downloading": False, "md_running": False, "download": {"downloaded": 1, "total": 4}}, **k),
              open(os.path.join(ARCHIVE, "_system", "tools", "status.json"), "w"))


def refused(body, word):
    try:
        server.plan(body)
    except server.Problem as e:
        return word in str(e)
    return False


RUN = os.path.join(ARCHIVE, "lactate__acid", "r1")
for d in ("04_extraction", "05_report", "02_fulltext/pdf"):
    os.makedirs(os.path.join(RUN, d))
ID = "lactate_acid_1"
json.dump({"run_id": ID, "analyte": "Lactate", "interferent": "acid", "aps": {"percent": 12.0}, "stages": {k: {"status": "completed"} for k in ("screening", "conversion", "extraction", "report")}},
          open(os.path.join(RUN, "00_parameters.json"), "w"))
rows = [{"row": 2, "label": "Have", "doi": "10.1/a", "status": "downloaded", "filename": "a.pdf"}, {"row": 3, "label": "Robot", "doi": "10.1/b", "status": "failed"},
        {"row": 4, "label": "Nowhere", "pmid": "123", "status": "nofulltext"}, {"row": 5, "label": "No id", "status": "nofulltext"}]
json.dump(rows, open(os.path.join(RUN, "02_fulltext", "download_summary.json"), "w"))
open(os.path.join(RUN, "02_fulltext", "pdf", "a.pdf"), "w").write("a")
time.sleep(0.05)
old = time.time() + 0.5
for f in ("04_extraction/t.csv", "05_report/r.md"):
    open(os.path.join(RUN, f), "w").write("x"); os.utime(os.path.join(RUN, f), (old, old))
status()

ok(server.fulltext_counts(RUN) == {"total": 4, "downloaded": 1, "missing": 2, "new": 0}, "the missing full texts with a DOI or PMID are counted")
p = server.plan({"op": "refetch", "run_id": ID, "model": "", "effort": "high"})
text = "\n".join(p["lines"] + p["warnings"])
ok("Try 2 missing full texts again" in text and "Robot" in text and "Nowhere" in text and "Have" not in text and "effort High" in text, "the plan names what is tried again")
ok("no source had a full text last time" in text and "Firefox is not answering" in text, "the plan says what may stay missing and that Firefox is away")
ok(refused({"op": "refetch", "run_id": "nope"}, "not found"), "an unknown run is refused")
status(queued=True)
ok(refused({"op": "refetch", "run_id": ID}, "already in the download queue"), "a run that is already in the queue is refused")
status()

started = []
server.apply_research = lambda params: started.append(params)
server.session_ready = lambda model: True
server.online = lambda provider="claude": True
server.apply_refetch({"run_id": ID, "model": "", "effort": "high"})
ok(open(os.path.join(ARCHIVE, "_system", "tools", "calls")).read().strip() == "retry --run-dir lactate__acid/r1", "the archive's own retry command is used, once")
state = lambda: server.refetch_load()[ID]["state"]
status(queued=True); server.refetch_step()
ok(state() == "fetching" and not started, "nothing starts while the request waits in the queue")
status(downloading=True); server.refetch_step()
status(md_running=True); server.refetch_step()
ok(state() == "fetching" and not started, "nothing starts while Firefox downloads or the converter works")
status(); server.refetch_step()
ok(state() == "nothing" and not started, "no new full text: no session, and the run says so")

server.apply_refetch({"run_id": ID, "model": "", "effort": "high"})
new = os.path.join(RUN, "02_fulltext", "pdf", "b.pdf")
open(new, "w").write("b"); os.utime(new, (old + 60, old + 60))
server.session_ready = lambda model: False
server.refetch_step()
ok(state() == "waiting" and not started, "signed out: the run waits for the sign-in instead of failing")
server.session_ready = lambda model: True
ok(server.refetch_step() == "continued" and state() == "continued", "a new full text: the run is continued")
ok(len(started) == 1 and started[0]["continue_run"] == ID and started[0]["effort"] == "high" and "1 full text arrived" in started[0]["_auto"], "the session continues this run, with the chosen effort")
server.refetch_step()
ok(len(started) == 1, "it is started only once")
json.dump({"archive": ARCHIVE, "auto_continue": False}, open(os.path.join(CONFIG, "config.json"), "w"))
server.apply_refetch({"run_id": ID, "model": "", "effort": ""}); server.refetch_step()
ok(state() == "ready" and len(started) == 1, "with continuing by itself switched off, the user starts the session")

# full texts the user opened in Firefox come one by one: one session for all of them
done = {k: "completed" for k in ("screening", "conversion", "extraction", "report")}
act = lambda minutes: AC.decide({"state": "done", "text": ""}, {"run": {"stages": done, "status": "report ready", "by_hand_minutes": minutes}, "new_pdfs": 2, "online": True}, {"count": 0})[0]
ok(act(1) == "wait" and act(6) == "continue" and act(None) == "continue", "after full texts opened by hand the manager waits a few minutes; after a download by Firefox it does not")
rows[1].update(status="downloaded", source="opened by you", filename="b.pdf")
json.dump(rows, open(os.path.join(RUN, "02_fulltext", "download_summary.json"), "w"))
os.utime(new)
m = server.by_hand_minutes(RUN, os.path.join(RUN, "02_fulltext", "pdf"))
ok(m is not None and m < 1, "a full text opened by hand is recognised in the archive's record")
print(f"missing full texts again: {n} checks passed")
