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

ok(DV.slug("  Thyroid-stimulating hormone (TSH) ") == "thyroid-stimulating-hormone-tsh" and DV.slug("ç") == "analyte", "folder names are plain")
ok(bool(DV.RUN_ID.fullmatch("20261207-101500_tsh")) and not DV.RUN_ID.fullmatch("../x"), "only the manager's own search ids are accepted")
ok(DV._col(0) == "A" and DV._col(25) == "Z" and DV._col(26) == "AA", "column letters")
print(f"discovery checks: all {n} passed")
