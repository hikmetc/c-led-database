#!/usr/bin/env python3
"""Pre-check of an extraction table against the inclusion criteria of the database.

It reads one table (the 29-column CSV an extraction produces) and reports, row by row, what the
database would reject on import and what it would point out for a person to decide. It changes
nothing: not the table, not the database. It is meant to be run right after an extraction, so
that problems are corrected at the source instead of being rejected later.

Usage
  python3 scripts/screen_table.py <table.csv> --analyte <folder or name>
  python3 scripts/screen_table.py <table.csv> --analyte "Magnesium" --system "Serum or plasma"
  options:
    --system TEXT     the specimen the analyte is defined for, for an analyte that is not in the
                      database yet (criterion 22 needs it)
    --aps NUMBER      the APS in percent that the table was extracted against. Criterion 17
                      (verdict against the number) uses it; without it the database's APS is used
    --online          also ask doi.org whether each DOI exists and Crossref whether the article
                      was retracted (only the DOIs are sent)
    --json            print the result as JSON instead of text

The exit code is 0 whenever the table could be read, whatever it reports.
"""
import argparse, csv, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("CLED_ROOT") or os.path.dirname(HERE)
sys.path.insert(0, HERE)
import registry as R  # noqa: E402
import screening as S  # noqa: E402
import textrules as TR  # noqa: E402

csv.field_size_limit(10 ** 7)


def main():
    ap = argparse.ArgumentParser(description="Pre-check an extraction table against the inclusion criteria. Changes nothing.")
    ap.add_argument("table")
    ap.add_argument("--analyte", required=True)
    ap.add_argument("--system", default="")
    ap.add_argument("--aps", type=float, default=None, help="the APS the table was extracted against, in percent")
    ap.add_argument("--online", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        with open(args.table, encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        print(f"The table could not be read: {e}")
        return 2
    folder = S.find_analyte(R.ANALYTES, args.analyte)
    notes = []
    if folder:
        info = dict(R.ANALYTES[folder], folder=folder)
        known = f"{info['component']} ({folder}), defined in: {info['system']}; APS {info['aps_percent']} %"
        if args.aps and abs(args.aps - float(info["aps_percent"])) > 1e-9:
            # the table was written against the APS of its run: judge its verdict sentences against that one
            notes.append(f"The verdicts of this table are checked against the APS of its run ({args.aps:g} %), not the database's "
                         f"({info['aps_percent']} %). On import the database recomputes every verdict from the numbers with its own APS.")
            info["aps_percent"] = args.aps
    else:
        slug = re.sub(r"[^a-z0-9]+", "_", args.analyte.lower()).strip("_") or "analyte"
        info = {"folder": slug, "component": args.analyte, "prefix": "", "synonyms": "", "system": args.system, "aps_percent": args.aps}
        known = (f"{args.analyte}: not in the database yet"
                 + (f"; specimen: {args.system}" if args.system else "; no --system given, so criterion 22 (specimen) is not applied")
                 + (f"; APS {args.aps:g} %" if args.aps else "; no --aps given, so criterion 17 (verdict against the number) is not applied"))
    doi_status = retracted = None
    if args.online:
        dois = [d for d in (S.row_doi(r) for r in rows) if d]
        cache = os.path.join(ROOT, "build")
        doi_status = S.check_dois(dois, os.path.join(cache, "doi_cache.json") if os.path.isdir(cache) else None)
        retracted = S.check_retractions(dois, os.path.join(cache, "retraction_cache.json") if os.path.isdir(cache) else None)
        unknown = sum(1 for v in list(doi_status.values()) + list(retracted.values()) if v is None)
        if unknown:
            notes.append(f"{unknown} online answers could not be obtained (no connection, or the DOI is unknown to the service); those rows are not judged on criteria 9 and 16.")
    exclude = os.path.basename(args.table) if folder and os.path.exists(os.path.join(ROOT, folder, "database", os.path.basename(args.table))) else None
    result = S.screen(rows, info, ROOT, exclude_file=exclude, doi_status=doi_status, retracted=retracted)
    sm = S.summary(result)

    missing = [c for c in S.DATA_FIELDS + ["Analyte", "Interferent", "Citation", "Full reference (from PDF)", "doi", "Sample type",
                                            "Clinical significance vs user APS"] if rows and c not in rows[0]]
    if args.json:
        print(json.dumps({"analyte": known, "summary": sm, "missing_columns": missing,
                          "rows": [r for r in result if r["reject"] or r["check"]]}, ensure_ascii=False, indent=1))
        return 0

    print(f"Pre-check against the inclusion criteria of the database (nothing is changed)\nTable: {args.table}\nAnalyte: {known}")
    if missing:
        print("\nColumns the criteria read are missing from this table, so some rules could not be applied:\n  " + "; ".join(missing))
    for line in notes:
        print(line)
    print(f"\n{sm['rows']} rows: {sm['rejected']} would be rejected on import, {sm['to_check']} more would be pointed out for a decision.")
    if any(e["code"] in ("duplicate", "same_result_elsewhere") and "database" in e["detail"] or e["code"] == "same_result_elsewhere"
           for r in result for e in r["reject"] + r["check"]):
        print("Rows listed as already in the database (criteria 8 and 12) are expected when this run repeats an interferent that was "
              "imported before: they are information, not something to correct or remove in this table.")
    if not args.online:
        print("DOIs were not checked online and retractions were not asked (criteria 9 and 16); add --online for that.")
    for label, key in (("WOULD BE REJECTED", "reject"), ("POINTED OUT (a person decides)", "check")):
        hits = [(r["row"], e) for r in result for e in r[key]]
        if not hits:
            continue
        print(f"\n{label}")
        by = {}
        for row, e in hits:
            by.setdefault((e["no"], e["title"]), []).append((row, e["detail"]))
        for (no, title), items in sorted(by.items()):
            print(f"  Criterion {no}: {title} ({len(items)} row{'s' if len(items) != 1 else ''})")
            for row, detail in items[:12]:
                print(f"    row {row}: {detail[:260]}")
            if len(items) > 12:
                print(f"    ... and {len(items) - 12} more rows: " + ", ".join(str(r) for r, _ in items[12:60]))
    if not sm["rejected"] and not sm["to_check"]:
        print("\nNothing to correct.")
    else:
        print("\nCorrect a row only from its source document. Where the source does not support a correction, leave the row and say so in the report.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
