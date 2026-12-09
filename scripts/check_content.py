#!/usr/bin/env python3
"""Content report: things in the evidence that a person should look at.

validate.py checks the structure of the database (headers, registry, ids, counts, the web
layer). This script reads what the cells say and lists rows where two statements of the same
row, or of the same source, do not agree. It is a report, not a gate: it changes nothing,
never fails the build, and decides nothing. Every finding is a question for the maintainer,
to be settled against the source document; nothing here may be "fixed" by guessing.

Usage:  python3 scripts/check_content.py            (after build_dataset.py)
Reads : build/cled.sqlite and <analyte>/database/*.csv
Writes: build/content_report.csv   (build/ is never committed and never published)

Checks
  doi_unbalanced           the derived DOI has unequal numbers of ( and )
  doi_broken_by_space      the doi cell is a DOI, a space and a short tail: possibly one DOI
                           split by the PDF text layer, so the derived DOI is only its first part
  pmid_two_dois            one PMID is attached to more than one DOI
  doi_two_pmids            one DOI is attached to more than one PMID
  reference_two_dois       the same full reference text carries more than one DOI
  citation_vs_reference    the author named in the citation file name is not in the full reference
  verdict_vs_number        the written APS verdict contradicts |percentage change| against the APS
  sign_vs_direction        the sign of the percentage change contradicts "Direction of effect"
  calculated_vs_reported   calculated and reported percentage change differ in sign or clearly in size
  same_result_two_tables   one source and the same numbers (baseline, final value, percentage
                           change) in two tables of the analyte: one measurement under two causes
  same_result_one_table    rows of one table that agree word for word in Interferent, baseline,
                           final value and percentage change
  comparator_as_interferent  the Interferent text names a comparator or control arm, and the row
                           carries an up or down direction
"""
import collections, csv, json, os, re, sqlite3, sys, traceback, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("CLED_ROOT") or os.path.dirname(HERE)
DB = os.path.join(ROOT, "build", "cled.sqlite")
OUT = os.path.join(ROOT, "build", "content_report.csv")
NOT_REPORTED = re.compile(r"(?i)^\s*(not (reported|stated|specified|comput|calcul|applicable)|none\b|n/?a\b|$)")


def number(v):
    v = (v or "").strip().replace("−", "-").replace(",", ".").rstrip("%").strip()
    try:
        f = float(v)
    except ValueError:
        return None
    return f if -1e6 < f < 1e6 else None


def lead_number(v):
    m = re.search(r"[-+]?\d+(?:[.,]\d+)?", (v or "").replace("\u2212", "-"))
    return float(m.group(0).replace(",", ".")) if m else None


def plain(s):
    """Letters and digits only, without accents, lower case: for comparing names and references."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", s.replace("ß", "ss")).strip()


def squash(s):
    return re.sub(r"\s+", " ", (s or "").replace("−", "-")).strip().lower()


def cited_author(citation):
    """The surname in a citation file name such as PMID123_Eriksson_et_al_2005_Clin_Chem.pdf,
    or None when the name does not follow that pattern."""
    m = re.search(r"([^/\\]+)\.pdf", unicodedata.normalize("NFC", citation or ""), re.I)
    if not m:
        return None
    parts = [p for p in re.split(r"[_\s\-]+", m.group(1)) if p]
    for i, p in enumerate(parts):
        if re.fullmatch(r"(18|19|20)\d{2}[a-z]?", p):          # the year: the author stands before it
            before = [q for q in parts[:i] if re.fullmatch(r"[A-ZÀ-Þ][A-Za-zÀ-ɏ]{3,}", q)
                      and q.lower() not in ("pmid", "et", "al", "and", "the", "study", "paper", "article", "full", "text", "suppl", "supplement", "file", "project", "abstract", "poster", "review", "letter",
                                            "figure", "table", "results", "background", "discussion", "methods", "conclusion", "conclusions",
                                            "summary", "introduction", "clinical", "hematology", "section", "page", "pages", "annex")]
            return before[0] if before else None
    return None


def main():
    if not os.path.exists(DB):
        print("content check: build/cled.sqlite not found, skipped")
        return 0
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT row_id, analyte_folder, source_file, source_row, doi, pmid, reference_full, citation, direction,"
                       " pct_change, aps_percent, aps_verdict, interferent_verbatim FROM evidence ORDER BY row_id").fetchall()
    raw_cache = {}
    try:
        absolute_default = {a["analyte_folder"] for a in json.load(open(os.path.join(ROOT, "meta", "analytes.json"), encoding="utf-8"))
                            if a.get("aps_kind") == "absolute"}
    except (OSError, ValueError):
        absolute_default = set()

    def raw(r):
        path = r["source_file"] if r["source_file"].startswith(r["analyte_folder"] + "/") else os.path.join(r["analyte_folder"], "database", r["source_file"])
        if path not in raw_cache:
            raw_cache[path] = list(csv.DictReader(open(os.path.join(ROOT, path), encoding="utf-8", newline="")))
        i = int(r["source_row"]) - 2
        return raw_cache[path][i] if 0 <= i < len(raw_cache[path]) else {}

    found = []

    def add(check, r, detail):
        found.append({"check": check, "row_id": r["row_id"], "table": r["source_file"], "row": r["source_row"], "detail": detail})

    by_pmid, by_doi, by_ref = collections.defaultdict(set), collections.defaultdict(set), collections.defaultdict(set)
    for r in rows:
        if r["pmid"] and r["doi"]:
            by_pmid[r["pmid"]].add(r["doi"].lower())
            by_doi[r["doi"].lower()].add(r["pmid"])
        if r["doi"] and r["reference_full"]:
            by_ref[plain(r["reference_full"])[:160]].add(r["doi"].lower())

    results = collections.defaultdict(list)          # one result of one source -> the rows that state it
    for r in rows:
        c = raw(r)
        doi_cell = (c.get("doi") or "").strip()
        if r["doi"] and r["doi"].count("(") != r["doi"].count(")"):
            add("doi_unbalanced", r, f"derived DOI: {r['doi']}")
        m = re.fullmatch(r"(10\.\d{4,9}/\S+)\s+([A-Za-z0-9][\w.\-/]{1,40})", doi_cell)
        if m:
            add("doi_broken_by_space", r, f"doi cell: \"{doi_cell}\"; derived DOI: {r['doi']}")
        if r["pmid"] and len(by_pmid.get(r["pmid"], ())) > 1:
            add("pmid_two_dois", r, f"PMID {r['pmid']} with DOIs: " + "; ".join(sorted(by_pmid[r["pmid"]])))
        if r["doi"] and len(by_doi.get(r["doi"].lower(), ())) > 1:
            add("doi_two_pmids", r, f"DOI {r['doi']} with PMIDs: " + "; ".join(sorted(by_doi[r["doi"].lower()])))
        if r["doi"] and r["reference_full"] and len(by_ref[plain(r["reference_full"])[:160]]) > 1:
            add("reference_two_dois", r, "the same reference text with DOIs: " + "; ".join(sorted(by_ref[plain(r["reference_full"])[:160]])))
        author = cited_author(c.get("Citation"))
        if author and r["reference_full"]:
            # compared without spaces, hyphens or accents, and with ue/oe/ae read as u/o/a, so that
            # ArbiolRoca finds "Arbiol-Roca" and Mueller finds "Müller"
            a, ref = plain(author).replace(" ", ""), plain(r["reference_full"]).replace(" ", "")
            variants = {a, a.replace("ue", "u").replace("oe", "o").replace("ae", "a")}
            loose = ref.replace("ue", "u").replace("oe", "o").replace("ae", "a")
            if not any(v in ref or v in loose for v in variants):
                add("citation_vs_reference", r, f"citation names \"{author}\"; full reference begins: {r['reference_full'][:90]}")

        pct, aps = r["pct_change"], r["aps_percent"]
        if pct is not None and (r["direction"] == "up" and pct < 0 or r["direction"] == "down" and pct > 0):
            add("sign_vs_direction", r, f"direction {r['direction']}; percentage change {pct:g} %")
        # the written verdict is about a percentage: not compared when the analyte's APS is an absolute value
        if pct is not None and aps and r["analyte_folder"] not in absolute_default:
            if r["aps_verdict"] == "exceeds" and abs(pct) < aps:          # a value exactly on the limit is not a contradiction
                add("verdict_vs_number", r, f"verdict says exceeds; |{pct:g} %| is not above the APS of {aps:g} %")
            if r["aps_verdict"] == "within" and abs(pct) > aps:
                add("verdict_vs_number", r, f"verdict says within; |{pct:g} %| is above the APS of {aps:g} %")
        calc, rep = number(c.get("Percentage change (calculated)")), number(c.get("Percentage change (as reported)"))
        if calc is not None and rep is not None:
            if calc * rep < 0 or abs(calc - rep) > max(1.0, 0.25 * max(abs(calc), abs(rep))):
                add("calculated_vs_reported", r, f"calculated {calc:g} %; reported {rep:g} %")
        if re.search(r"(?i)\bcomparator\b|\bcontrol (arm|group|sample|tube|condition)\b|\bnegative control\b", r["interferent_verbatim"] or "") \
                and r["direction"] in ("up", "down"):
            add("comparator_as_interferent", r, f"Interferent: {(r['interferent_verbatim'] or '')[:110]}")

        base, final, pc = (squash(c.get(k)) for k in ("Baseline analyte concentration", "Final analyte concentration", "Percentage change (calculated)"))
        source = (r["doi"] or "").lower() or plain(r["reference_full"])[:160]
        # the same measurement is worded differently from table to table, so it is recognised by
        # its numbers: the first number of the baseline, of the final value, and the change
        nums = tuple(lead_number(v) for v in (base, final, pc))
        if source and None not in nums and not any(NOT_REPORTED.match(v) for v in (base, final, pc)):
            results[(r["analyte_folder"], source) + nums].append((r, base, final, pc))

    for group in results.values():
        tables = sorted({g["source_file"] for g, *_ in group})
        if len(tables) > 1:
            for g, base, final, pc in group:
                add("same_result_two_tables", g, f"{base[:60]} -> {final[:60]} ({pc}) also in: " + "; ".join(os.path.basename(t) for t in tables if t != g["source_file"]))
        # inside one table, only rows that also agree word for word, Interferent included: the
        # same numbers under different conditions are separate results
        same = collections.defaultdict(list)
        for g, base, final, pc in group:
            same[(g["source_file"], squash(g["interferent_verbatim"]), base, final, pc)].append(g)
        for (_, _, base, final, pc), twins in same.items():
            if len(twins) > 1:
                for g in twins:
                    add("same_result_one_table", g, f"{base[:60]} -> {final[:60]} ({pc}) with the same Interferent text in {len(twins)} rows of this table")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["check", "row_id", "table", "row", "detail"])
        w.writeheader()
        w.writerows(sorted(found, key=lambda x: (x["check"], x["row_id"])))
    counts = collections.Counter(x["check"] for x in found)
    print(f"content check: {len(found)} findings in {len({x['row_id'] for x in found})} of {len(rows)} rows (a report for the maintainer; it does not fail the build)")
    for check, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {check:<26} {n:>5} rows")
    print("  details: build/content_report.csv")
    return 0


if __name__ == "__main__":
    try:
        main()
    except Exception:                    # a report must never stop the build
        print("content check: could not be completed (the build goes on):")
        traceback.print_exc(file=sys.stdout)
    sys.exit(0)
