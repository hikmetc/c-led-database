#!/usr/bin/env python3
"""Checks of manager/discovery.py that need no interface: the tables built from an evidence
file, and the Excel workbook (read back as the plain zip of XML files it is)."""
import os, re, sys, tempfile, zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import discovery as DV  # noqa: E402

n = 0


def ok(cond, what):
    global n
    if not cond:
        sys.exit(f"FAILED: {what}")
    n += 1


def row(interferent, category, direction, method, citation, pmid, doi):
    return dict(zip(DV.COLUMNS, [interferent, category, "analytical", "not reported", direction, method, "not reported", "serum", "review",
                                 citation, pmid, doi, "PubMed", "PubMed abstract"]))


rows = [row("Biotin", "EXO-DRUG", "↓", "immunoassay", "B cite.", "2", "none"),
        row("hemolysis", "END-HEMOLYSIS", "↔", "not reported", "A cite.", "1", "10.1/A"),
        row("Hemolysis", "END-HEMOLYSIS", "↑", "Platform <X> & \"Y\"", "C cite.", "none", "https://doi.org/10.1/c"),
        row("Hemolysis", "END-HEMOLYSIS", "↑", "Platform <X> & \"Y\"", "A cite, other method.", "1", "10.1/a")]
skill = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_skill")
inv, ev, refs = DV.tables(rows, skill)
ok([e["interferent"] for e in inv] == ["Hemolysis", "Biotin"], "interferents are merged whatever their capitals and ordered by the taxonomy")
ok(inv[0]["sources"] == 2 and len(refs) == 3, "a work counts once per interferent, whether it is cited by DOI, DOI link or PMID")
ok(inv[0]["directions"] == "↑, ↔" and inv[0]["methods"] == "Platform <X> & \"Y\"", "directions are ordered and 'not reported' is not listed as a method")
ok([r["ref"] for r in ev] == [1, 1, 2, 3], "evidence rows carry the number of their reference")

with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "t.xlsx")
    DV.write_xlsx(path, [("Interference list", ["Interferent", "No. of sources"], [[e["interferent"], e["sources"]] for e in inv], [30, 12]),
                         ("Evidence: all/rows?", DV.COLUMNS, [[r[c] for c in DV.COLUMNS] for r in ev], [20] * 14),
                         ("Empty", ["A"], [], [10])])
    z = zipfile.ZipFile(path)
    ok(z.testzip() is None and "xl/worksheets/sheet3.xml" in z.namelist(), "the workbook is a valid archive with one part per sheet")
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    for name in z.namelist():
        ET.fromstring(z.read(name))                                     # every part is well-formed XML
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    ok([s.get("name") for s in wb.find("m:sheets", ns)] == ["Interference list", "Evidence  all rows ", "Empty"], "sheet names are made valid for Excel")
    s1 = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    cells = {c.get("r"): c for c in s1.iter("{%s}c" % ns["m"])}
    ok(cells["A2"].find("m:is/m:t", ns).text == "Hemolysis" and cells["B2"].find("m:v", ns).text == "2" and cells["B2"].get("t") is None, "text stays text and a count is a number")
    s2 = ET.fromstring(z.read("xl/worksheets/sheet2.xml"))
    texts = [t.text for t in s2.iter("{%s}t" % ns["m"])]
    ok("Platform <X> & \"Y\"" in texts and "↑" in texts, "special characters and arrows survive")
    ok(s2.find("m:autoFilter", ns).get("ref") == "A1:N5" and ET.fromstring(z.read("xl/worksheets/sheet3.xml")).find("m:autoFilter", ns) is None, "the filter covers the table; an empty sheet has none")
    try:
        import openpyxl
        book = openpyxl.load_workbook(path)
        ok(book["Interference list"]["B2"].value == 2 and book.worksheets[1].max_row == 5, "openpyxl reads the workbook")
    except ImportError:
        pass

# plan usage: the newest report wins, and a window that has reset is said to have reset
import json, time
with tempfile.TemporaryDirectory() as tmp:
    DV.QUOTA = os.path.join(tmp, "quota.json")
    DV._quota.clear()
    ok(DV.quota() is None, "no usage is shown before a session has reported it")
    win = lambda u, r: {"unifiedWindows": {"five_hour": {"utilization": u, "resetsAt": r, "status": "allowed"}, "seven_day": {"utilization": 0.5, "resetsAt": time.time() + 9e4}}}
    DV.note_quota(win(0.42, time.time() + 3600), "2026-12-08T08:00:00.000Z")
    DV.note_quota(win(0.10, time.time() + 3600), "2026-12-08T07:00:00.000Z")
    q = DV.quota()
    ok([w["percent"] for w in q["windows"]] == [42, 50] and not q["windows"][0]["reset_passed"] and q["minutes_ago"] >= 0, "an older report never replaces a newer one")
    DV.note_quota(win(0.99, time.time() - 60), "2026-12-08T09:00:00.000Z")
    ok(DV.quota()["windows"][0]["reset_passed"] and json.load(open(DV.QUOTA))["windows"][0]["percent"] == 99, "a window whose reset time has passed is marked; the report is kept on disk")
    DV.note_quota({"status": "allowed"}, "2026-12-08T10:00:00.000Z")
    ok(DV.quota()["windows"][0]["percent"] == 99, "a report without figures changes nothing")

# completion: steps required by the mode, read from the search log
with tempfile.TemporaryDirectory() as tmp:
    log = {"interferents": ["Hemolysis", "Biotin"], "not_applicable": {"PRE-TUBE": "no tube"}, "queries": [
        {"db": "pubmed", "category": "END-HEMOLYSIS", "round": 1}, {"db": "crossref", "category": "END-HEMOLYSIS", "round": 1},
        {"db": "pubmed", "category": "EXO-DRUG", "round": 1}, {"db": "crossref", "category": "EXO-DRUG", "round": 1},
        {"db": "pubmed", "category": "EXO-DRUG", "interferent": "biotin", "round": 2}, {"db": "crossref", "category": "EXO-DRUG", "interferent": "Biotin", "round": 2}]}
    json.dump(log, open(os.path.join(tmp, "search_log.json"), "w"))
    c = DV.completion(tmp, "deep", "running", [], {}, skill)
    ok(c["steps"][0] == {"label": "Categories searched in both databases", "done": 2, "total": 2} and c["steps"][1]["done"] == 1 and c["steps"][1]["total"] == 2 and c["percent"] == 55,
       "deep: a category counts when both databases were searched, one marked not applicable is not required, and each interferent needs its own search")
    c = DV.completion(tmp, "quick", "running", [1], {"coverage": {"ok": True}, "table": {"ok": True}}, skill)
    ok(c["steps"][1] == {"label": "Confirming round", "done": 1, "total": 1} and c["percent"] == 90, "fast: the confirming round replaces the per-interferent searches; without the report it is not complete")
    ok(DV.completion(tmp, "quick", "done", [1], {}, skill)["percent"] == 100, "a finished search is 100 %")
    ok(DV.completion(os.path.join(tmp, "none"), "deep", "running", [], {}, skill)["percent"] == 0, "nothing done is 0 %")
ok("END-HEMOLYSIS" in DV.quick_core(skill) and len(DV.quick_core(skill)) == 13, "the fast search's categories fall back to the skill's documented list")

ok(DV.slug("  Thyroid-stimulating hormone (TSH) ") == "thyroid-stimulating-hormone-tsh" and DV.slug("ç") == "analyte", "folder names are plain")
ok(bool(DV.RUN_ID.fullmatch("20261207-101500_tsh")) and not DV.RUN_ID.fullmatch("../x"), "only the manager's own search ids are accepted")
done = {"screening": "completed", "download": "completed (with missing)", "conversion": "completed", "extraction": "completed", "report": "completed"}
c = DV.pipeline_completion({"stages": done, "status": "report ready", "total": 22, "downloaded": 10, "no_fulltext": 7, "failed": 5}, "done")
ok(c["percent"] == 100 and c["steps"][1] == {"label": "Full texts", "done": 1, "total": 1, "note": "10 of 22 obtained · 7 with no full text at any source · 5 could not be fetched"},
   "a finished run whose download closed with missing papers is complete, and says what is missing")
c = DV.pipeline_completion({"stages": {"screening": "completed", "download": "running"}, "total": 22, "downloaded": 11}, "running")
ok(c["percent"] == 30 and c["steps"][1]["done"] == 11 and c["steps"][1]["total"] == 22 and "note" not in c["steps"][1], "while the download runs it counts by its files")
c = DV.pipeline_completion({"stages": {"screening": "completed", "download": "skipped", "conversion": "skipped", "extraction": "not applicable", "report": "completed"}, "total": 0}, "done")
ok(c["percent"] == 100 and c["steps"][1] == {"label": "Full texts", "done": 1, "total": 1, "note": "not needed"}, "a finished search without an eligible article is complete: the stages it had no need for do not hold it back")
ok(DV.pipeline_completion(None, "running")["percent"] == 0 and DV.pipeline_completion({"stages": done, "status": "report ready"}, "failed")["percent"] == 99, "no run is 0 %, and only a session that ended well reaches 100 %")
ok(DV._col(0) == "A" and DV._col(25) == "Z" and DV._col(26) == "AA", "column letters")

# Gemini CLI support: provider detection, settings.json (thinkingLevel / thinkingBudget + MCP), stream-json parsing
ok(DV.provider_of("gemini-2.5-pro") == "gemini" and DV.provider_of("gemini-3-flash-preview") == "gemini" and DV.provider_of("claude-sonnet-4-6") == "claude" and DV.provider_of("") == "claude", "provider_of distinguishes Gemini vs Claude")
with tempfile.TemporaryDirectory() as tmp:
    p4 = DV.write_gemini_settings(os.path.join(tmp, "g4", "settings.json"), {"pubmed-search": {"command": "uv"}}, model="gemini-4-neon", effort="xhigh")
    c4 = json.load(open(p4))
    ok(c4["modelConfigs"]["overrides"][0]["modelConfig"]["generateContentConfig"]["thinkingConfig"] == {"thinkingLevel": "XHIGH"}, "Gemini 4 Neon uses thinkingLevel XHIGH for xhigh")
    p3 = DV.write_gemini_settings(os.path.join(tmp, "g3", "settings.json"), {"pubmed-search": {"command": "uv"}, "crossref-search": {"command": "uv"}}, model="gemini-3-pro-preview", effort="high")
    c3 = json.load(open(p3))
    ok(c3["mcp"]["allowed"] == ["crossref-search", "pubmed-search"] and c3["modelConfigs"]["overrides"][0]["modelConfig"]["generateContentConfig"]["thinkingConfig"] == {"thinkingLevel": "HIGH"}, "Gemini 3.x uses thinkingLevel and MCP allowlist")
    p25 = DV.write_gemini_settings(os.path.join(tmp, "g25", "settings.json"), {"pubmed-search": {}}, model="gemini-2.5-pro", effort="medium")
    c25 = json.load(open(p25))
    ok(c25["modelConfigs"]["overrides"][0]["modelConfig"]["generateContentConfig"]["thinkingConfig"] == {"thinkingBudget": 8192}, "Gemini 2.5 uses thinkingBudget")
    glog = os.path.join(tmp, "gemini.jsonl")
    with open(glog, "w", encoding="utf-8") as fh:
        for ev in (
            {"type": "init", "session_id": "s1", "model": "gemini-2.5-pro"},
            {"type": "message", "role": "assistant", "content": "Searching ", "delta": True},
            {"type": "message", "role": "assistant", "content": "PubMed now.", "delta": True},
            {"type": "tool_use", "tool_name": "mcp__pubmed-search__pubmed_search", "parameters": {"query": "creatinine interference"}},
            {"type": "result", "status": "success", "stats": {"duration_ms": 120000, "tool_calls": 4}},
        ):
            fh.write(json.dumps(ev) + "\n")
    lines, res = DV.read_stream(glog)
    ok(lines == ["Searching PubMed now.", "→ pubmed-search__pubmed_search: creatinine interference"], "Gemini stream-json deltas and tool_use are parsed")
    ok(res["ok"] is True and res["turns"] == 4 and res["minutes"] == 2.0, "Gemini result event stats are parsed")

# Antigravity CLI (agy) support: runtime routing, slug resolution, zero-API-billing env stripping, MCP config, stream-json parsing
ok(DV.gemini_runtime("gemini-4-neon") == "agy" and DV.gemini_runtime("gemini-helium") == "agy" and DV.gemini_runtime("gemini-2.5-pro") == "gemini",
   "gemini_runtime sends the older Gemini CLI models to Gemini CLI and every other Gemini model to Antigravity")
listed = DV.parse_agy_models("Fetching available models...\ngemini-4-neon-high\tGemini Neon (High)\ngemini-4-neon-xhigh\tGemini Neon (XHigh)\n"
                             "gemini-4-neon-low\tGemini Neon (Low)\ngemini-4-carbon-medium\tGemini Carbon (Medium)\ngemini-4-carbon-high\tGemini Carbon (High)\n"
                             "gemini-pro-orchestrator-neon\tOrchestrator (Neon)\nclaude-opus-5-5-low\tClaude Opus 5.5 (Low)\n")
ok(listed == {"gemini-4-neon": {"label": "Gemini Neon", "efforts": ["low", "high", "xhigh"]},
              "gemini-4-carbon": {"label": "Gemini Carbon", "efforts": ["medium", "high"]}},
   "the model list is read from `agy models`: one entry per model with its efforts, without orchestrators or other vendors")
ok(DV.agy_model_slug("gemini-4-neon", "xhigh", listed) == "gemini-4-neon-xhigh" and DV.agy_model_slug("gemini-4-neon", "max", listed) == "gemini-4-neon-xhigh"
   and DV.agy_model_slug("gemini-4-neon", "", listed) == "gemini-4-neon-high", "an effort the model has is used; max is xhigh; no effort is high")
ok(DV.agy_model_slug("gemini-4-neon", "medium", listed) == "gemini-4-neon-low" and DV.agy_model_slug("gemini-4-carbon", "xhigh", listed) == "gemini-4-carbon-high"
   and DV.agy_model_slug("gemini-4-carbon", "low", listed) == "gemini-4-carbon-medium", "an effort the model lacks falls to the nearest lower one, else the lowest it has")
ok(DV.agy_model_slug("gemini-4-neon-low", "high", listed) == "gemini-4-neon-low", "a full model id is kept as it is")
prof = DV.seatbelt_profile(["/tmp/run folder"], ["/tmp/run folder/_system/tools"])
ok("(deny file-write* (require-not (require-any (subpath \"" + os.path.realpath("/tmp/run folder") + "\")" in prof and "/private/var/folders" in prof,
   "the sandbox profile allows writing only in the given folders and the temporary folders")
ok("(deny file-write* (subpath \"" + os.path.realpath("/tmp/run folder/_system/tools") + "\"))" in prof, "a protected folder inside them stays closed")
ok(os.path.expanduser("~/.ssh") in prof and os.path.expanduser("~/.claude.json") in prof and "Keychains" not in prof,
   "keys and sign-ins of other programs cannot be read; the keychain, where the CLI keeps its own sign-in, can")
cmd = DV.agy_command("/x/agy", "do it", "gemini-4-neon", "high", ["/tmp/run"], sandbox=True)
ok(cmd[:2] == ["/usr/bin/sandbox-exec", "-p"] and cmd[3:5] == ["/x/agy", "--no-server"] and "--dangerously-skip-permissions" in cmd and "--sandbox" not in cmd,
   "an Antigravity session runs inside the macOS sandbox, in its own process, without its own bypassable terminal sandbox")
ok(json.loads(cmd[cmd.index("--settings") + 1]) == {"permissions": {"deny": ["read_url(*)", "execute_url(*)"]}}, "its web tools are switched off")
ok(os.path.realpath(os.path.expanduser("~/.gemini/antigravity-cli")) in cmd[2] and os.path.realpath(os.path.expanduser("~/.gemini/antigravity-cli/settings.json")) in cmd[2],
   "it may write its own state folder but not its settings")
ok(DV.agy_command("/x/agy", "do it", "gemini-4-neon", "high", ["/tmp/run"], sandbox=False)[0] == "/x/agy", "with the sandbox switched off in the settings it runs as before")
clean_env = DV.subscription_only_env({"PATH": "/usr/bin", "GEMINI_API_KEY": "secret", "GOOGLE_API_KEY": "secret2", "GOOGLE_GENAI_USE_VERTEXAI": "true", "GOOGLE_GENAI_USE_GCA": "1"})
ok(clean_env == {"PATH": "/usr/bin"}, "subscription_only_env strips all paid API / Vertex / GCA variables")
with tempfile.TemporaryDirectory() as tmp:
    mcp_p = DV.write_agy_mcp_config(tmp, {"pubmed-search": {"command": "uv"}})
    ok(mcp_p.endswith(os.path.join(".agents", "mcp_config.json")) and json.load(open(mcp_p))["mcpServers"]["pubmed-search"]["command"] == "uv", "write_agy_mcp_config writes .agents/mcp_config.json")
    alog = os.path.join(tmp, "agy.jsonl")
    with open(alog, "w", encoding="utf-8") as fh:
        for ev in (
            {"event": "init", "conversation_id": "c1", "init": {"cwd": tmp, "model": "gemini-4-neon-high"}},
            {"event": "step_update", "step_update": {"step_type": "agent_response", "state": "ACTIVE", "text_delta": "Checking "}},
            {"event": "step_update", "step_update": {"step_type": "agent_response", "state": "DONE", "text_delta": "PubMed."}},
            {"event": "step_update", "step_update": {"step_type": "tool", "state": "DONE", "tool_name": "mcp__pubmed-search__pubmed_search", "tool_info": {"name": "mcp__pubmed-search__pubmed_search", "parameters": {"query": "troponin hemolysis"}}}},
            {"event": "result", "result": {"status": "SUCCESS", "response": "Done.", "duration_seconds": 90.0, "num_turns": 3}},
        ):
            fh.write(json.dumps(ev) + "\n")
    with open(alog, "a", encoding="utf-8") as fh:
        for ev in ({"event": "step_update", "step_update": {"step_type": "tool", "state": "DONE", "tool_name": "call_mcp_tool", "tool_info": {"name": "call_mcp_tool",
                    "parameters": {"Arguments": {"max_results": 3, "query": "hemolysis potassium"}, "ServerName": "pubmed-search", "ToolName": "pubmed_search"}}}},
                   {"event": "step_update", "step_update": {"step_type": "tool", "state": "ERROR", "tool_name": "write_file", "tool_info": {"name": "write_file",
                    "parameters": {"Path": "/x/y.txt"}, "error": {"type": "TOOL_ERROR", "message": "open /x/y.txt: operation not permitted"}}}}):
            fh.write(json.dumps(ev) + "\n")
    alines, ares = DV.read_stream(alog)
    ok(alines[:2] == ["Checking PubMed.", "→ pubmed-search__pubmed_search: troponin hemolysis"], "Antigravity stream-json step_update events are parsed")
    ok(alines[2:] == ["→ pubmed-search__pubmed_search: hemolysis potassium", "→ write_file: /x/y.txt (failed: open /x/y.txt: operation not permitted)"],
       "Antigravity's search-server calls show the server, tool and query; a failed step is shown with its error")
    ok(ares["ok"] is True and ares["turns"] == 3 and ares["minutes"] == 1.5, "Antigravity stream-json result event is parsed")

# Antigravity CLI (agy) Gemini quota parsing & subscription-only live fetch
j_rows = json.dumps([
    {"group": "Claude and GPT models", "limit": "5-hour", "remaining_percent": 10, "resets_at": "2026-12-18T18:00:00Z"},
    {"group": "Gemini models", "limit": "5-hour", "remaining_percent": 78, "resets_at": "2026-12-18T16:30:00Z"},
    {"group": "Gemini models", "limit": "Weekly", "remaining_percent": 64, "resets_at": "2026-12-24T12:00:00Z"},
])
p_rows = DV.parse_agy_usage(j_rows)
ok(p_rows and [w["key"] for w in p_rows["windows"]] == ["five_hour", "seven_day"], "parse_agy_usage orders 5-hour then weekly windows")
ok(p_rows["windows"][0]["percent"] == 22 and p_rows["windows"][0]["remaining"] == 78, "parse_agy_usage converts remaining_percent to used & remaining and ignores Claude/GPT pool")
ok(p_rows["windows"][1]["percent"] == 36 and p_rows["windows"][1]["remaining"] == 64, "parse_agy_usage parses weekly Gemini pool")

j_nested = json.dumps({
    "groups": [
        {"name": "Claude / GPT", "windows": {"five_hour": {"remainingFraction": 0.05}}},
        {"name": "Gemini Pro & Flash", "windows": {"five_hour": {"remainingFraction": 0.85, "resetsAt": time.time() + 7200}, "seven_day": {"utilization": 0.40, "resetsAt": time.time() + 3e5}}},
    ]
})
p_nested = DV.parse_agy_usage(j_nested)
ok(p_nested["windows"][0]["percent"] == 15 and p_nested["windows"][0]["remaining"] == 85 and p_nested["windows"][1]["percent"] == 40 and p_nested["windows"][1]["remaining"] == 60, "parse_agy_usage handles nested groups, fractions, and utilization")

txt_out = """Model Group         Limit     Remaining   Resets
Claude & GPT        5-hour    12% left    in 1h 10m
Gemini models       5-hour    91% left    in 3h 45m
Gemini models       Weekly    72% left    in 5d 2h
"""
p_txt = DV.parse_agy_usage(txt_out)
ok(p_txt and p_txt["windows"][0]["percent"] == 9 and p_txt["windows"][0]["remaining"] == 91 and p_txt["windows"][1]["percent"] == 28 and p_txt["windows"][1]["remaining"] == 72, "parse_agy_usage falls back to plain-text agy usage table")

with tempfile.TemporaryDirectory() as tmp:
    DV.AGY_QUOTA = os.path.join(tmp, "agy_quota.json")
    DV._agy_quota.clear()
    ok(DV.agy_quota(refresh=False) is None, "agy_quota returns None before first fetch")
    fake_agy = os.path.join(tmp, "fake_agy.py")
    open(fake_agy, "w", encoding="utf-8").write(
        "#!/usr/bin/env python3\nimport json, os, sys\n"
        "assert 'GEMINI_API_KEY' not in os.environ and 'GOOGLE_API_KEY' not in os.environ, 'API key leaked!'\n"
        "print(json.dumps({'groups': [{'name': 'Gemini models', 'windows': [{'window': '5-hour', 'remaining_percent': 82, 'resets_in': 'in 2h 30m'}, {'window': '7-day', 'remaining_percent': 55, 'resets_in': 'in 4d'}]}]}))\n"
    )
    os.chmod(fake_agy, 0o755)
    old_key = os.environ.get("GEMINI_API_KEY")
    os.environ["GEMINI_API_KEY"] = "must-be-stripped"
    try:
        live_q = DV.agy_quota(refresh=True, agy=fake_agy)
    finally:
        if old_key is None:
            os.environ.pop("GEMINI_API_KEY", None)
        else:
            os.environ["GEMINI_API_KEY"] = old_key
    ok(live_q and live_q["windows"][0]["percent"] == 18 and live_q["windows"][0]["remaining"] == 82 and live_q["windows"][1]["percent"] == 45 and live_q["windows"][1]["remaining"] == 55, "agy_quota(refresh=True) runs with subscription_only_env and caches to disk")
    DV._agy_quota.clear()
    cached_q = DV.agy_quota(refresh=False)
    ok(cached_q and cached_q["windows"][0]["remaining"] == 82 and os.path.isfile(DV.AGY_QUOTA), "agy_quota(refresh=False) reloads cached quota from agy_quota.json")
print(f"discovery checks: all {n} passed")
