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
ok(DV.pipeline_completion(None, "running")["percent"] == 0 and DV.pipeline_completion({"stages": done, "status": "report ready"}, "failed")["percent"] == 99, "no run is 0 %, and only a session that ended well reaches 100 %")
ok(DV._col(0) == "A" and DV._col(25) == "Z" and DV._col(26) == "AA", "column letters")
print(f"discovery checks: all {n} passed")
