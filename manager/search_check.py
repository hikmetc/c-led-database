#!/usr/bin/env python3
"""Whether the literature search of a run is complete, from the searches as they were made.

search_server.py writes every search of a run to 01_screening/searches.jsonl. A session cannot
close the screening while one of the parts below is missing (archive_guard.py asks here). What
counts is what was read, not what the session says it did:

- PubMed: at least 7 different queries (the skill's families P1 to P7), each read to the end. A
  query with more than 1,000 records may stay unread when narrower ones took its place; the
  session then says so, per query, under stages.screening.search_gaps.
- Crossref: at least 8 different queries (C1 to C8) with 100 records read, one of them limited to
  old works (until-pub-date) and one to recent works (from-pub-date). Only the order by relevance
  counts: by date, Crossref lists every work that shares one word with the query, from 1648 on.
- Similar articles and references: followed for every article on the shortlist that is in PubMed;
  with an empty shortlist, similar articles of at least one of the nearest articles.
- The screening log has a line for every record found.
"""
import csv, glob, json, os, re

PUBMED_QUERIES, CROSSREF_QUERIES, CROSSREF_ROWS, TOO_BROAD = 7, 8, 100, 1000


def norm(text):
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def begin(run):
    """Start the record of a run, so that a session whose searches are not recorded is noticed."""
    os.makedirs(os.path.join(run, "01_screening"), exist_ok=True)
    open(os.path.join(run, "01_screening", "searches.jsonl"), "a", encoding="utf-8").close()


def searches(run):
    """The searches of the run, or None without a record (no session of this manager worked on it)."""
    try:
        lines = open(os.path.join(run, "01_screening", "searches.jsonl"), encoding="utf-8").read().splitlines()
    except OSError:
        return None
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass                                     # a line cut off when the Mac went to sleep or was switched off
    return out


def newest(run, key):
    found = glob.glob(os.path.join(glob.escape(run), "01_screening", f"*_{key}.csv")) + glob.glob(os.path.join(glob.escape(run), "01_screening", f"*_{key}_v*.csv"))
    return max(found, key=os.path.getmtime) if found else None


def table(path):
    if not path or not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return [r for r in csv.DictReader(fh) if any(isinstance(v, str) and v.strip() for v in r.values())]


def gaps(run, explained=()):
    """What is missing, as sentences for the session. `explained`: search_gaps of the parameters."""
    log = searches(run)
    if log is None:
        return []
    said = {norm(g.get("query")) for g in explained or () if isinstance(g, dict) and norm(g.get("why"))}
    out, done = [], [s for s in log if not s.get("error")]

    read, total, texts = {}, {}, {}
    for s in done:
        if s.get("database") == "PubMed" and s.get("tool") == "search":
            q = norm(s["query"])
            read.setdefault(q, set()).update(s.get("ids") or [])      # date slices of a query count towards the query
            total[q] = max(total.get(q, 0), int(s.get("total") or 0))
            texts[q] = s["query"]
    if len(read) < PUBMED_QUERIES:
        out.append(f"PubMed: {len(read)} different queries were made; the families P1 to P7 need at least {PUBMED_QUERIES}.")
    for q in read:
        missing = total[q] - len(read[q])
        if missing > max(2, total[q] // 100) and not (total[q] > TOO_BROAD and q in said):
            out.append(f"PubMed: {missing} of {total[q]} records of this query were not read: {texts[q]}" +
                       ("  (read on with offset, or, because it is this broad, name the narrower queries that took its place under search_gaps)" if total[q] > TOO_BROAD else "  (read on with offset)"))

    rows, limits = {}, set()
    for s in done:
        if s.get("database") == "Crossref" and s.get("sort") == "relevance":
            key = (norm(s["query"]), norm(s.get("filter")))
            n, full = rows.get(key, (set(), CROSSREF_ROWS))
            n.update(s.get("ids") or [])
            rows[key] = (n, min(CROSSREF_ROWS, int(s.get("total") or 0)))
    complete = [k for k, (n, full) in rows.items() if len(n) >= full - 2]
    for k in complete:
        limits.update(x for x in ("until-pub-date", "from-pub-date") if x in k[1])
    if len(complete) < CROSSREF_QUERIES:
        out.append(f"Crossref: {len(complete)} different queries were read with {CROSSREF_ROWS} records; the families C1 to C8 need at least {CROSSREF_QUERIES}" +
                   (f" ({len(rows) - len(complete)} more were read only in part)" if len(rows) > len(complete) else "") + ".")
    for limit, what in (("until-pub-date", "old works (C7, until-pub-date:1995-12-31)"), ("from-pub-date", "the newest works (C8, from-pub-date)")):
        if limit not in limits:
            out.append(f"Crossref: no query was limited to {what}.")

    followed = {k: {p for s in done if s.get("tool") == "related" and s.get("kind") == k for p in s.get("seeds") or []} for k in ("similar", "references")}
    seeds = [p for r in table(newest(run, "shortlist")) for p in re.findall(r"^\d+$", (r.get("PMID") or "").strip())]
    for kind, words in (("similar", "Similar articles"), ("references", "References")):
        left = [p for p in dict.fromkeys(seeds) if p not in followed[kind]]
        if left:
            out.append(f"{words} were not followed for {len(left)} shortlisted article(s): PMID {', '.join(left[:30])}{' ...' if len(left) > 30 else ''}  (pubmed_related, kind={kind})")
    if not seeds and not followed["similar"] and any(read.values()):
        out.append("Similar articles were not followed for any article  (pubmed_related with the PMIDs of the articles nearest to the question, although none was eligible)")

    found, screened = len(table(os.path.join(run, "01_screening", "found_records.csv"))), len(table(newest(run, "screening_log")))
    if screened < found - max(2, found // 50):
        out.append(f"The screening log has {screened} lines; {found} records were found (01_screening/found_records.csv), and each needs its decision.")
    return out


def summary(run):
    """The searches of the run in one line."""
    log = searches(run) or []
    ok = [s for s in log if not s.get("error")]
    n = lambda db, tool: len({(norm(s.get("query")), norm(s.get("filter")), s.get("sort"), tuple(s.get("seeds") or ()), s.get("kind")) for s in ok if s.get("database") == db and s.get("tool") == tool})
    return (f"{n('PubMed', 'search')} PubMed queries, {n('Crossref', 'search')} Crossref queries, {n('PubMed', 'related')} look-ups of similar or cited articles, "
            f"{len(table(os.path.join(run, '01_screening', 'found_records.csv')))} records found, {len(log) - len(ok)} failed calls")
