#!/usr/bin/env python3
"""A stand-in for Claude Code in the manager tests. It behaves like an unattended pipeline
session: it prints stream-json events, creates a run folder with an extraction table in the
archive it is started in, and ends with a result event. It uses no network and no model."""
import csv, datetime, glob, json, os, sys, time

args = sys.argv[1:]
SIGNED_OUT = os.environ.get("MANAGER_TEST_SIGNED_OUT")       # a file: while it exists, Claude Code is not signed in
if args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": not (SIGNED_OUT and os.path.exists(SIGNED_OUT)), "authMethod": "claude.ai"}))
    sys.exit(0)
if args[:2] == ["auth", "login"]:                            # the user finishes the sign-in: the file goes
    print("Opening browser to sign in…\nIf the browser didn't open, visit:\nhttps://claude.ai/oauth/authorize?test=1", flush=True)
    time.sleep(1.5)
    if SIGNED_OUT and os.path.exists(SIGNED_OUT):
        os.remove(SIGNED_OUT)
    sys.exit(0)
prompt = args[args.index("-p") + 1]
archive = os.getcwd()
model = args[args.index("--model") + 1] if "--model" in args else ""
effort = args[args.index("--effort") + 1] if "--effort" in args else ""

if prompt.startswith("Reply with"):          # the manager asking whether a model works
    if model == "claude-bad-1":
        print('API Error: 404 {"type":"error","error":{"type":"not_found_error","message":"model: claude-bad-1"}}')
        sys.exit(1)
    print("OK")
    sys.exit(0)


def emit(event):
    print(json.dumps(event), flush=True)


def say(text):
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})


def tool(name, **inp):
    emit({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}})


# Claude Code reports the account's usage windows while it works
emit({"type": "rate_limit_event", "written_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
      "rate_limit_info": {"status": "allowed", "unifiedWindows": {
          "five_hour": {"utilization": 0.3, "resetsAt": int(time.time()) + 7200, "status": "allowed"},
          "seven_day": {"utilization": 0.87, "resetsAt": int(time.time()) + 300000, "status": "allowed"}}}})

if effort:
    say(f"Started with effort {effort}.")

if "laboratory-interference-discovery" in prompt:      # a literature screening: the run folder is the cwd
    import re
    analyte = re.search(r"^analyte: (.*)$", prompt, re.M).group(1)
    mode = re.search(r"^mode: (\w+)", prompt, re.M).group(1)
    resumed = "already holds working files" in prompt
    say(f"Discovery ({mode}) for {analyte}." + (" Continuing from the working files." if resumed else ""))
    tool("mcp__pubmed-search__pubmed_search", query=f"{analyte}[Title/Abstract] AND interference[tiab]")
    tool("mcp__crossref-search__crossref_search", query=f"{analyte} interference")
    if analyte == "slow":
        time.sleep(600)                  # the test stops this session
        sys.exit(0)
    H = ["Interferent", "Category", "Testing phase", "Mechanism", "Direction of effect", "Affected method/platform", "Reported effect",
         "Sample type", "Evidence type", "Citation", "PMID", "DOI", "Found in", "Data source"]
    rows = [
        ["Hemolysis", "END-HEMOLYSIS", "preanalytical", "release of intracellular content", "↑", "immunoassay, \"Platform A\"", "+12 % at 5 g/L hemoglobin",
         "serum", "interference study (spiking)", "Able A, Baker B. Hemolysis and the assay. J Test. 2001;1(2):3-4.", "11111111", "10.1000/test.1", "PubMed+Crossref", "PubMed abstract"],
        ["Hemolysis", "END-HEMOLYSIS", "preanalytical", "not reported", "↔", "LC-MS/MS", "no effect up to 10 g/L", "plasma", "method comparison",
         "Clark C. A second look. J Test. 2005;5:6-7.", "none", "10.1000/test.2", "Crossref", "Crossref abstract"],
        ["Biotin", "EXO-DRUG", "analytical", "streptavidin-biotin capture", "↓", "immunoassay", "not reported", "serum", "case report",
         "Dunn D, Evans E. Biotin, again. Lab Lett. 2019;9:1.", "22222222", "none", "PubMed", "title (direction stated in title)"],
        ["Gel separator tube", "PRE-TUBE", "preanalytical", "adsorption to the gel", "↓", "not reported", "-8 % after 24 h", "serum", "patient samples",
         "Able A, Baker B. Hemolysis and the assay. J Test. 2001;1(2):3-4.", "11111111", "10.1000/test.1", "PubMed+Crossref", "PubMed abstract"],
    ]
    queries = [{"id": "Q001", "round": 1, "db": "pubmed", "category": "GEN-DISCOVERY", "interferent": None, "query": "q1", "total": 40, "screened": 40, "relevant": 3, "new_interferents": ["Hemolysis", "Biotin"]},
               {"id": "Q002", "round": 1, "db": "crossref", "category": "GEN-DISCOVERY", "interferent": None, "query": "q2", "total": None, "screened": 50, "relevant": 2, "new_interferents": ["Gel separator tube"], "stopped": "25 consecutive irrelevant"},
               {"id": "Q003", "round": 2, "db": "pubmed", "category": "EXO-DRUG", "interferent": "Biotin", "query": "q3", "total": 5, "screened": 5, "relevant": 1, "new_interferents": []}]
    if resumed:
        rows.append(["Heparin", "EXO-DRUG", "analytical", "not reported", "↑/↓", "immunoassay", "not reported", "plasma", "review",
                     "Ford F. Heparin and friends. Rev Test. 2020;2:9.", "33333333", "10.1000/test.3", "PubMed", "PubMed abstract"])
        queries.append({"id": "Q004", "round": 3, "db": "crossref", "category": "EXO-DRUG", "interferent": "Heparin", "query": "q4", "total": None, "screened": 25, "relevant": 1, "new_interferents": []})
    json.dump({"analyte": analyte, "not_applicable": {}, "interferents": sorted({r[0] for r in rows}), "queries": queries}, open("search_log.json", "w"))
    json.dump({"works": [], "summary": {"unique_works": 60 if resumed else 45, "in_both": 5, "pubmed_only": 20, "crossref_only": 20, "no_identifier": 0}}, open("merged.json", "w"))
    with open("evidence.csv", "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows([H] + rows)
    time.sleep(1.5)
    if analyte == "partial" and not resumed:       # the session ends without a result, as at a plan limit
        say("You have reached your usage limit.")
        sys.exit(1)
    if analyte == "offline" and not resumed:       # the connection is lost: Claude Code reports an error result
        emit({"type": "result", "subtype": "success", "is_error": True, "result": "API Error: Can't reach the API server (ENOTFOUND)",
              "num_turns": 3, "total_cost_usd": 0.0, "duration_ms": 2000})
        sys.exit(1)
    open("report.md", "w", encoding="utf-8").write(f"# Interference inventory: {analyte}\n\nPubMed and Crossref were searched ({mode}).\n")
    say(f"Report ready: {len(rows)} evidence rows.")
    emit({"type": "result", "subtype": "success", "is_error": False, "result": f"Done: {len(rows)} rows.", "num_turns": 6,
          "total_cost_usd": 0.0, "duration_ms": 3000})
    sys.exit(0)

# a research session: the manager opened its run; everything goes into that folder, which is the cwd
import re
run_id, run_dir = re.search(r"Its run_id is (\S+) and its folder is\n\s+(.*)$", prompt, re.M).groups()
archive = re.search(r"^- The literature archive is (.*?)\. It is already connected", prompt, re.M).group(1)
params = os.path.join(run_dir, "00_parameters.json")
p = json.load(open(params))
say("Parameters received. Working in the run folder.")
tool("Bash", command=re.search(r"^\s+(python3 .*) <command>", prompt, re.M).group(1) + " status")
if "slow" in p["interferent"]:
    say("A long search is starting.")
    time.sleep(600)                      # the test stops this session
    sys.exit(0)
p["stages"] = {"screening": {"status": "completed", "shortlist": 3}, "extraction": {"status": "completed", "rows": 3}}
json.dump(p, open(params, "w"))
tool("mcp__pubmed-search__pubmed_search", query=f"{p['analyte']} AND {p['interferent']}")
time.sleep(float((re.search(r"wait (\d+)", p["interferent"]) or [0, 1.5])[1]))
src = sorted(glob.glob(os.path.join(archive, "potassium__testcause", "*", "04_extraction", "*.csv")))[0]
rows = list(csv.reader(open(src, encoding="utf-8", newline="")))
out = [rows[0]]
for i, r in enumerate(rows[1:4]):
    r = list(r)
    r[rows[0].index("Baseline analyte concentration")] += f" [{'research' if p['interferent'] == 'research stub' else p['interferent']} {i}]"
    out.append(r)
with open(os.path.join("04_extraction", f"{run_id}_extraction_table.csv"), "w", encoding="utf-8", newline="") as fh:     # relative: the cwd is the run folder
    csv.writer(fh).writerows(out)
say("Table ready: 3 rows. Report written.")
emit({"type": "result", "subtype": "success", "is_error": False, "result": "Done: 3 rows.", "num_turns": 4,
      "total_cost_usd": 0.0, "duration_ms": 2000})
