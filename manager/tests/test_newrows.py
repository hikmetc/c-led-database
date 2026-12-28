#!/usr/bin/env python3
"""What a repeated search has that the database does not (newrows.py), the prompt and plan of a
repeated search, and continuing a run at once. Works in a throwaway copy; no session is started."""
import atexit, collections, csv, json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WORK = tempfile.mkdtemp()
atexit.register(shutil.rmtree, WORK, True)
ARCHIVE, CONFIG = os.path.join(WORK, "archive"), os.path.join(WORK, "config")
os.environ.update(MANAGER_CONFIG_DIR=CONFIG, MANAGER_CLAUDE=os.path.join(HERE, "fake_claude.py"))
os.makedirs(os.path.join(ARCHIVE, "_system", "tools")); os.makedirs(CONFIG)
json.dump({"archive": ARCHIVE}, open(os.path.join(CONFIG, "config.json"), "w"))
open(os.path.join(ARCHIVE, "_system", "tools", "literature_archive.py"), "w").write(
    "import json, os\nprint(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'status.json')).read())\n")
sys.path.insert(0, os.path.join(HERE, ".."))
import server  # noqa: E402
import newrows as NR  # noqa: E402

n = 0


def ok(cond, what, seen=None):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}" + (f"\n  {seen!r}" if seen is not None else ""))


HDR = server.header()
NOT = "not reported in the information source"


def row(cit, ref, doi="", change="10", base="4.0", final="4.4", platform="P1", **k):
    r = {c: NOT for c in HDR}
    r.update({HDR[0]: "Lactate", "Citation": cit, "Full reference (from PDF)": ref, "doi": doi or NOT, "Percentage change (calculated)": change,
              "Baseline analyte concentration": base, "Final analyte concentration": final, "Platform/Brand/Method": platform, "Sample type": "Human plasma"})
    r.update(k)
    return r


# a database of one analyte with two causes
DB = os.path.join(WORK, "db"); os.makedirs(os.path.join(DB, "lac", "database"))
A = ("Alpha 2001.pdf", "Alpha B, Coder D. Lactate stability in heparinised whole blood during delayed processing. Clin Chem 2001;47:1-5")
B = ("Beta 1990.pdf", "Beta C. Storage temperature and glycolysis in unseparated specimens of healthy volunteers. Scand J 1990;50:2-9")
C = ("Gamma 2010.pdf", "Gamma E. Tourniquet time and metabolite concentrations before venous sampling. Ann Biochem 2010;47:3-8")


def save(name, rows):
    with open(os.path.join(DB, "lac", "database", name), "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, HDR); w.writeheader(); w.writerows(rows)


save("delay.csv", [row(*A, "10.1234/alpha"), row(*A, "10.1234/alpha", change="20", final="4.8"), row(*B)])
save("tourniquet.csv", [row(*C, "10.1234/gamma", change="5", final="4.2")])
MAP = {"delay.csv": "delay", "tourniquet.csv": "tourniquet"}
run = [
    row("p3 Alpha.pdf", "Alpha et al. 2001", "https://doi.org/10.1234/ALPHA", change="33", final="5.3"),          # 1 known article, other wording and numbers
    row("Delta 2020.pdf", "Delta F. A new article on lactate in delayed samples of patients. Clin Biochem 2020;1:1", "10.1234/delta"),   # 2 new
    row("Delta 2020.pdf p4", NOT, "10.1234/delta", change="12", final="4.5"),                                     # 3 new, same article
    row(B[0] + " p2", "Beta C (1990) Storage temperature and glycolysis in unseparated specimens of healthy volunteers", change="7", final="4.3"),   # 4 no identifier: title and year agree
    row(*C, "10.1234/gamma", change="5", final="4.2"),                                                            # 5 other cause, the same numbers
    row(*C, "10.1234/gamma", change="9", final="4.36"),                                                           # 6 other cause, a new result
]
r = NR.compare(run, DB, "lac", "delay", MAP)
by = {a["state"]: a for a in r["articles"]}
ok(by["covered"]["rows"] == [1] and not by["covered"]["add"], "an article the database has is left out, although its rows are worded and calculated differently", r)
ok(by["new"]["rows"] == [2, 3] and by["new"]["add"], "a new article is added; rows that share only its DOI belong to it", r)
ok(by["maybe"]["rows"] == [4] and not by["maybe"]["add"] and by["maybe"]["db_tables"] == ["delay.csv"], "without an identifier, the same year and title is pointed out and left to the user", r)
ok(by["other_cause"]["free"] == [6] and by["other_cause"]["same"] == 1 and by["other_cause"]["add"], "an article known under another cause brings its new results, not the same numbers again", r)
ok(r["summary"]["new_rows"] == 3 and r["summary"]["new_articles"] == 2, "the summary counts what would be added", r["summary"])
ok(NR.compare(run[:1], DB, "lac", "delay", MAP)["summary"]["new_rows"] == 0, "a run that brings nothing new says so")
x = NR.compare(run[1:3], DB, "lac", "delay", MAP, earlier=collections.Counter({tuple(run[1].values()): 1}))["articles"][0]
ok(x["free"] == [2] and x["left_out_before"] == 1, "a row the criteria rejected before does not come back", x)
x = NR.compare(run[1:3], DB, "lac", "delay", MAP, history=run[1:3])["articles"][0]
ok(x["state"] == "removed" and not x["add"], "rows that were taken out of the table earlier do not come back by themselves", x)
two = [row("Eps 2015.pdf", "Eps G. Completely different matters of potassium in serum tubes compared here. J 2015;1:1", "10.1234/eps1"),
       row("Eps 2015b.pdf", "Eps G. Completely different matters of sodium in plasma tubes compared there. J 2015;1:9", "10.1234/eps2")]
ok(NR.compare(two, DB, "lac", "delay", MAP)["summary"]["articles"] == 2, "two articles with similar titles and different DOIs stay two")
ok({a["doi"] for a in NR.known_articles(DB, "lac", "delay", MAP)} == {"10.1234/alpha", ""}, "the known articles of a cause are listed for a repeated search")

# a repeated search takes its names from the earlier run and tells the session what is known
RUN = os.path.join(ARCHIVE, "lactate__delay", "r1")
for d in ("04_extraction", "05_report", "02_fulltext/pdf"):
    os.makedirs(os.path.join(RUN, d))
json.dump({"run_id": "lactate_delay_1", "created": "2026-12-01T10:00:00+03:00", "analyte": "Lactate", "interferent": "delay", "aps": {"text": "%12", "percent": 12.0},
           "scope": {"sample_type": "blood", "human_only": True}, "stages": {k: {"status": "completed"} for k in ("screening", "conversion", "extraction", "report")}},
          open(os.path.join(RUN, "00_parameters.json"), "w"))
server.known_articles = lambda run_id: [{"doi": "10.1234/alpha", "pmid": "77", "label": "Alpha"}, {"doi": "", "pmid": "", "label": "Beta 1990.pdf"}]
server.research_ready = lambda: {"claude": "x", "signed_in": True, "signin": {}, "gemini": None, "gemini_signed_in": False, "agy": None, "agy_signed_in": False, "pubmed": True,
                                 "crossref": True, "archive_tool": True, "firefox_minutes_ago": 0, "firefox_polling": True, "converter_ready": True, "ok": True}
server.require_signin = lambda: None
p = server.plan({"op": "research", "repeat_of": "lactate_delay_1", "model": "", "effort": "medium"})
text, params = "\n".join(p["lines"]), server.PLANS[p["token"]]["params"]
ok("Analyte: Lactate" in text and "Interferent: delay" in text and "%12" in text and "Sample type: blood" in text and "2 articles the database already has" in text, "the plan of a repeated search names it and says what is not extracted again", text)
prompt = server.research_prompt(params, ARCHIVE, run={"run_id": "new_1", "folder": "lactate__delay/new", "path": os.path.join(ARCHIVE, "lactate__delay", "new")})
ok("analyte: Lactate" in prompt and "continue the run" not in prompt and "DOI 10.1234/alpha; PMID 77" in prompt and "- Beta 1990.pdf" in prompt and "read every PubMed query to its end" in prompt and "search-check" in prompt,
   "the session starts a new run, reads every query to its end and gets the list of known articles", prompt[:600])
ok("THIS REPEATS" not in server.research_prompt({k: v for k, v in params.items() if k != "repeat_of"}, ARCHIVE, run={"run_id": "new_1", "folder": "f", "path": ARCHIVE + "/f"}), "a first search is told nothing of this")
try:
    server.plan({"op": "research", "repeat_of": "nope"}); ok(False, "an unknown earlier search is refused")
except server.Problem as e:
    ok("not found" in str(e), "an unknown earlier search is refused")

# continue at once
started = []
server.apply_research = started.append
server.session_ready = lambda model: True
st = {"id": "s", "running": False, "params": {"continue_run": "lactate_delay_1"}, "model": "m", "effort": "medium", "started": "2026-12-01T10:00:00", "log": os.path.join(WORK, "none.jsonl")}
open(st["log"], "w").write("")
server.research_sessions = lambda: [dict(st)]
status = lambda **k: json.dump(dict({"status": "report ready", "queued": False, "downloading": False, "md_running": False, "download": {}}, **k), open(os.path.join(ARCHIVE, "_system", "tools", "status.json"), "w"))


def refused(word):
    try:
        server.continue_now("s")
    except server.Problem as e:
        return word in str(e)
    return False


status(md_running=True)
ok(refused("converter") and not started, "nothing starts while the converter works")
status()
server.continue_now("s")
ok(len(started) == 1 and started[0]["continue_run"] == "lactate_delay_1" and started[0]["model"] == "m" and started[0]["effort"] == "medium", "Continue now starts the session at once, with the same model and effort", started)
st["running"] = True
ok(refused("still running") and len(started) == 1, "never two sessions")
print(f"new rows and repeated searches: {n} checks passed")
