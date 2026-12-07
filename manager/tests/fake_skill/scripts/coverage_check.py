#!/usr/bin/env python3
"""Stand-in for the skill's coverage gate: passes when the log has a query in both databases."""
import json, sys

log = json.load(open(sys.argv[1], encoding="utf-8"))
mode = sys.argv[sys.argv.index("--mode") + 1] if "--mode" in sys.argv else "deep"
dbs = {q.get("db") for q in log.get("queries", [])}
if {"pubmed", "crossref"} <= dbs:
    print(f"PASS (stand-in, mode {mode}): {len(log['queries'])} queries, {len(log.get('interferents', []))} interferents")
    sys.exit(0)
print("GAPS (stand-in): a database was not searched")
sys.exit(1)
