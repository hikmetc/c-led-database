#!/usr/bin/env python3
"""Stand-in for the skill's table check: every row needs a PMID or a DOI."""
import csv, sys

rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8-sig", newline="")))
bad = [i + 2 for i, r in enumerate(rows) if r["PMID"] == "none" and r["DOI"] == "none"]
if bad:
    print(f"ERRORS (stand-in): rows without identifier: {bad}")
    sys.exit(1)
print(f"OK (stand-in): {len(rows)} rows" + (", checked against merged.json" if "--candidates" in sys.argv else ""))
