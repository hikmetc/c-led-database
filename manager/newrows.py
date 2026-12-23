#!/usr/bin/env python3
"""What a run of the archive has that the database does not have yet.

A search that is repeated, or continued with new full texts, brings the same articles again. Its
rows for an article that is in the database already are another extraction of the same results, in
other words: comparing cells would take them for new. The comparison is therefore by article. An
article of the run is

  new          no row of the analyte comes from it: its rows are added
  other_cause  it is in the database only under another cause of the analyte: its rows are added
               (a row with the very same numbers is not)
  covered      it has rows under this cause: its rows are left out
  removed      its rows were in this very table once and were taken out: left out, as decided then
  maybe        its identifiers differ, but year and title agree with an article under this cause:
               left out, for a person to decide

Nothing is changed here."""
import collections
import csv
import os
import re

import screening as SC
import textrules as TR

STOP = {"with", "from", "that", "this", "using", "study", "effect", "effects", "their", "between", "journal", "clinical"}


def _cell(row, name):
    v = (row.get(name) or "").strip()
    return "" if v.lower().startswith("not reported") else v


def identity(row, corrections):
    """The names one article goes by in a row: DOI, PubMed ID, full reference."""
    cit, ref = _cell(row, "Citation"), _cell(row, "Full reference (from PDF)")
    doi, pmid = SC.row_doi(row), SC.row_pmid(row)
    fix = TR.correction_for(corrections, doi, " ".join([_cell(row, "doi"), cit, ref]))
    if fix:
        doi, pmid = fix["doi"] or doi, fix["pmid"] or pmid
    keys = set()
    if doi:
        keys.add("doi:" + doi.lower())
    if pmid:
        keys.add("pmid:" + str(pmid))
    plain = TR.plain(ref)
    if len(plain) > 40:
        keys.add("ref:" + plain[:160])
    if not keys and cit:
        keys.add("cit:" + TR.plain(cit))
    text = f"{ref} {cit}"
    year = re.search(r"\b(?:18|19|20)\d{2}\b", re.sub(r"10\.\d{4,9}/\S+", " ", text))
    words = {w for w in TR.plain(ref or cit).split() if len(w) > 3 and not w.isdigit() and w not in STOP}
    return {"keys": keys, "doi": (doi or "").lower(), "year": year.group(0) if year else "", "words": words,
            "label": re.sub(r"\s+", " ", cit or ref)[:160]}


def group(rows, corrections):
    """[(number, row)] -> articles: rows that share any name of the article belong together."""
    articles, by_key = [], {}
    for n, row in rows:
        me = identity(row, corrections)
        hits = {id(by_key[k]): by_key[k] for k in me["keys"] if k in by_key}
        if hits:
            first, *others = hits.values()
            for o in others:                             # this row shows that two groups are one article
                first["rows"] += o["rows"]
                first["keys"] |= o["keys"]
                articles.remove(o)
        else:
            first = {"keys": set(), "rows": [], "doi": "", "year": "", "words": set(), "label": ""}
            articles.append(first)
        first["keys"] |= me["keys"]
        first["rows"].append((n, row))
        for k in ("doi", "year", "label"):
            first[k] = first[k] or me[k]
        first["words"] = first["words"] or me["words"]
        for k in first["keys"]:
            by_key[k] = first
    return articles


def _alike(a, b):
    """Same year and mostly the same title words. Two different DOIs need nearly all of them."""
    if not a["year"] or a["year"] != b["year"]:
        return False
    small = min(len(a["words"]), len(b["words"]))
    if small < 5:
        return False
    share = len(a["words"] & b["words"]) / small
    return share >= (0.9 if a["doi"] and b["doi"] and a["doi"] != b["doi"] else 0.7)


def database_rows(root, folder, table_map):
    """[({file, cause}, row)] of every table of the analyte."""
    out, base = [], os.path.join(root, folder, "database")
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        if name.endswith(".csv"):
            with open(os.path.join(base, name), encoding="utf-8-sig", newline="") as fh:
                out += [({"file": name, "cause": table_map.get(name)}, r) for r in csv.DictReader(fh)]
    return out


def compare(rows, root, folder, cause, table_map, dest_name="", earlier=None, history=()):
    """rows: the run's rows as dicts. earlier: Counter of row tuples left out of this table before.
    history: rows (dicts) the run's own table held in any saved version.
    -> {"articles": [...], "summary": {...}}; row numbers are 1-based, as in the screening."""
    corrections = SC.identifier_corrections(root)
    there = database_rows(root, folder, table_map)
    for where, _ in there:
        if where["file"] == dest_name:
            where["cause"] = cause                       # the run's own table is this cause, whatever its rows say
    db = group(list(there), corrections)
    db_key = {k: a for a in db for k in a["keys"]}
    same = {SC.duplicate_key(r) for _, r in there} | {k for k in (SC.row_result_key(r) for _, r in there) if k}
    earlier = collections.Counter(earlier or {})
    once = {SC.duplicate_key(r) for r in history} | {k for k in (SC.row_result_key(r) for r in history) if k}
    out = []
    for a in group(list(enumerate(rows, 1)), corrections):
        hits = [x for x in {id(db_key[k]): db_key[k] for k in a["keys"] if k in db_key}.values()]
        maybe = [] if hits else [x for x in db if _alike(a, x) and any(w["cause"] == cause for w, _ in x["rows"])]
        found = [w for x in hits or maybe for w, _ in x["rows"]]
        here = [w for w in found if w["cause"] == cause]
        state = "maybe" if maybe else "new" if not found else "covered" if here else "other_cause"
        repeated, before, free = [], [], []
        for n, row in a["rows"]:
            t = tuple((v or "") for v in row.values())
            if earlier[t] > 0:
                earlier[t] -= 1
                before.append(n)
            elif SC.duplicate_key(row) in same or SC.row_result_key(row) in same:
                repeated.append(n)
            else:
                free.append(n)
        if state in ("new", "other_cause") and free:
            back = [n for n, row in a["rows"] if n in free and (SC.duplicate_key(row) in once or SC.row_result_key(row) in once)]
            if len(back) == len(free):
                state = "removed"
        out.append({"label": a["label"], "doi": a["doi"], "state": state, "rows": [n for n, _ in a["rows"]], "free": free,
                    "same": len(repeated), "left_out_before": len(before), "db_rows": len(here or found),
                    "db_tables": sorted({w["file"] for w in here or found}), "add": state in ("new", "other_cause") and bool(free)})
    order = {"new": 0, "other_cause": 1, "maybe": 2, "removed": 3, "covered": 4}
    out.sort(key=lambda x: (order[x["state"]], x["rows"][0]))
    adding = [x for x in out if x["add"]]
    return {"articles": out, "summary": {"rows": len(rows), "articles": len(out), "new_articles": len(adding),
                                         "new_rows": sum(len(x["free"]) for x in adding), "states": dict(collections.Counter(x["state"] for x in out))}}


def known_articles(root, folder, cause, table_map):
    """The articles that have rows under this cause, for a search that is repeated."""
    rows = [(w, r) for w, r in database_rows(root, folder, table_map) if w["cause"] == cause]
    return [{"doi": a["doi"], "pmid": next((k[5:] for k in a["keys"] if k.startswith("pmid:")), ""), "label": a["label"]}
            for a in group(rows, SC.identifier_corrections(root))]
