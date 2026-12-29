#!/usr/bin/env python3
"""The PubMed and Crossref tools of the unattended sessions.

The screening skill asks for searches that are read to the end, for similar articles and for
reference lists. This server can do all of that, on NCBI's and Crossref's public interfaces and
without a key: it pages through a result, returns up to 200 PubMed records or 100 Crossref records
per call, reads up to 50 abstracts at once, and follows an article to the articles similar to it,
to its references and to the articles that cite it.

A record a session has seen already is counted, not listed again: the searches of one screening
overlap, and reading the same titles many times costs usage and finds nothing.

All sessions of this Mac share one pace towards each database (Turns, search_gate.py). A request
that is refused, times out or meets a server error is made again before the session hears of it.

With EFLM_SEARCH_RUN set to a run folder, every search is written down there as it was made:
01_screening/searches.jsonl (one line per call) and 01_screening/found_records.csv (every record
found, once). search_check.py reads them to see whether the search is complete.

    python3 search_server.py <pubmed-search|crossref-search>
"""
import csv, datetime, fcntl, html, json, os, re, sys, threading, time
import http.client, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import search_gate as G  # noqa: E402

EUTILS = os.environ.get("EFLM_EUTILS_URL") or "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
CROSSREF = os.environ.get("EFLM_CROSSREF_URL") or "https://api.crossref.org/works"
AGENT = "literature-search/1.0"                       # names no person and no project
TIMEOUT = 45                                          # seconds; a Crossref search takes 5 to 20
PAUSES = (3, 10, 30, 60)                              # seconds before a failed request is made again
PUBMED_PAGE, CROSSREF_PAGE = 200, 100
FIELDS = ["database", "pmid", "doi", "year", "first_author", "source", "title", "found_by"]


class Failed(Exception):
    """A search that was not made; the text goes to the session."""


# ----------------------------------------------------------------------------- the databases
def fetch(turns, url, data=None):
    """The body of the answer. Waits for its turn, and asks again when the database refuses."""
    pauses = [float(x) for x in os.environ["EFLM_SEARCH_PAUSES"].split(",")] if os.environ.get("EFLM_SEARCH_PAUSES") else PAUSES
    body = urllib.parse.urlencode(data).encode() if data else None
    for pause in (*pauses, None):
        turns.wait()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, {"User-Agent": AGENT}), timeout=TIMEOUT) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code}"
            if e.code != 429 and e.code < 500:
                raise Failed(why)
            if e.code == 429 and pause:
                turns.pause(pause)                   # nobody asks for this long
                continue
        except (OSError, http.client.HTTPException) as e:
            why = "no answer in time" if isinstance(e, TimeoutError) or "timed out" in str(e) else f"no connection ({e})"
        if pause is None:
            raise Failed(f"{why}, after {len(pauses) + 1} tries")
        time.sleep(pause)


def eutils(turns, program, **params):
    raw = fetch(turns, f"{EUTILS}/{program}.fcgi", dict(params, db="pubmed"))
    if params.get("retmode") != "json":
        return raw
    try:
        d = json.loads(raw, strict=False)
    except ValueError:
        raise Failed("PubMed answered with something that is no result")
    error = d.get("error") or d.get("ERROR") or (d.get("esearchresult") or {}).get("ERROR")
    if error:
        raise Failed(f"PubMed: {error}")
    return d


def summaries(turns, pmids):
    """The records of these PMIDs, in the same order."""
    if not pmids:
        return []
    d = eutils(turns, "esummary", id=",".join(pmids), retmode="json").get("result") or {}
    out = []
    for p in pmids:
        s = d.get(p) or {}
        doi = next((a.get("value", "") for a in s.get("articleids") or [] if a.get("idtype") == "doi"), "")
        out.append({"database": "PubMed", "pmid": p, "doi": doi, "year": str(s.get("pubdate", ""))[:4],
                    "first_author": ((s.get("authors") or [{}])[0]).get("name", ""), "source": s.get("source", ""),
                    "title": s.get("title", "") or "(no title)", "note": ", ".join(t for t in s.get("pubtype") or [] if t != "Journal Article" and not t.startswith("Research Support"))})
    return out


def text_of(node):
    return re.sub(r"\s+", " ", "".join(node.itertext())).strip() if node is not None else ""


def article(node):
    """One PubMed article as text. Identifiers come from the article's own list only: its
    reference list holds the identifiers of other articles."""
    cit, art = node.find("MedlineCitation"), node.find("MedlineCitation/Article")
    if cit is None or art is None:
        return ""
    ids = {a.get("IdType"): text_of(a) for a in node.findall("PubmedData/ArticleIdList/ArticleId")}
    authors = [" ".join(x for x in (text_of(a.find("LastName")), text_of(a.find("Initials"))) if x) or text_of(a.find("CollectiveName"))
               for a in art.findall("AuthorList/Author")]
    j = art.find("Journal")
    date = text_of(j.find("JournalIssue/PubDate")) if j is not None else ""
    issue = "".join(x for x in (text_of(j.find("JournalIssue/Volume")), f"({text_of(j.find('JournalIssue/Issue'))})" if j.find("JournalIssue/Issue") is not None else "") if x) if j is not None else ""
    parts = [(a.get("Label"), text_of(a)) for a in art.findall("Abstract/AbstractText")]
    mesh = [text_of(m.find("DescriptorName")) for m in cit.findall("MeshHeadingList/MeshHeading")]
    links = [f"{c.get('RefType')}: {text_of(c.find('RefSource'))}" + (f" (PMID {text_of(c.find('PMID'))})" if c.find("PMID") is not None else "")
             for c in cit.findall("CommentsCorrectionsList/CommentsCorrections") if c.get("RefType") != "Cites"]
    lines = [f"PMID: {text_of(cit.find('PMID'))}", f"DOI: {ids.get('doi') or 'none in PubMed'}", f"PMCID: {ids['pmc']}" if ids.get("pmc") else "",
             f"Title: {text_of(art.find('ArticleTitle'))}", f"Authors: {', '.join(authors) or 'none given'}",
             f"Journal: {text_of(j.find('Title')) if j is not None else ''}; {date}; {issue}: {text_of(art.find('Pagination/MedlinePgn'))}",
             f"Publication types: {', '.join(text_of(p) for p in art.findall('PublicationTypeList/PublicationType'))}",
             f"MeSH: {'; '.join(mesh)}" if mesh else "", *links,
             "Abstract: " + (" ".join((f"{label}: " if label else "") + t for label, t in parts) or "none in PubMed")]
    return "\n".join(x for x in lines if x)


# ----------------------------------------------------------------------------- the record of the searches
class Record:
    """What this session was shown, and the two files of the run when there is a run."""

    def __init__(self, run):
        self.dir = os.path.join(run, "01_screening") if run and os.path.isdir(run) else None
        self.shown, self.lock = set(), threading.Lock()

    def new(self, keys):
        """The keys not shown in this session before; from now on they count as shown."""
        with self.lock:
            fresh = [k for k in dict.fromkeys(keys) if k not in self.shown]
            self.shown.update(fresh)
        return fresh

    def write(self, entry, records=()):
        if not self.dir:
            return
        os.makedirs(self.dir, exist_ok=True)
        entry = dict({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}, **entry)
        # one lock for both files: the PubMed and the Crossref server of a run write to the same two
        with self.lock, open(os.path.join(self.dir, "searches.jsonl"), "a+", encoding="utf-8") as log:
            fcntl.flock(log, fcntl.LOCK_EX)
            log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            log.flush()
            path = os.path.join(self.dir, "found_records.csv")
            known = set()
            if os.path.exists(path):
                with open(path, encoding="utf-8", newline="") as fh:
                    for r in csv.DictReader(fh):
                        known.update(keys_of(r))
            with open(path, "a", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, FIELDS, extrasaction="ignore")
                if fh.tell() == 0:
                    w.writeheader()
                for r in records:
                    if not known.intersection(keys_of(r)):
                        known.update(keys_of(r))
                        w.writerow(dict(r, found_by=entry.get("query") or f"{entry.get('kind')} of {', '.join(entry.get('seeds') or [])}"))


def keys_of(r):
    return [k for k in (r.get("pmid") and "pmid:" + r["pmid"], r.get("doi") and "doi:" + r["doi"].lower()) if k]


def listing(record, records, first, show_all):
    """The records as text: one line each, those shown earlier in the session only counted. A
    result of a few records is a look-up of certain articles and always listed."""
    show_all = show_all or len(records) <= 5
    fresh = {k for r in records for k in record.new([(keys_of(r) or [r["title"]])[0]])}
    lines, again = [], 0
    for i, r in enumerate(records, first):
        if not show_all and (keys_of(r) or [r["title"]])[0] not in fresh:
            again += 1
            continue
        lines.append(f"{i}. " + " | ".join(x for x in (r["pmid"] and "PMID " + r["pmid"], r["year"] or "no year", r["first_author"], r["source"], r["title"],
                                                      r["doi"] and "doi:" + r["doi"], r.get("note")) if x))
    if again:
        lines.append(f"({again} further records of this part were listed to this session before and are not repeated; show_all=true lists them.)")
    return "\n".join(lines)


def number(args, name, default, most):
    try:
        return max(0, min(int(args.get(name) if args.get(name) not in (None, "") else default), most))
    except (TypeError, ValueError):
        raise Failed(f"{name} must be a whole number")


def words(args, name):
    value = str(args.get(name) or "").strip()
    if not value:
        raise Failed(f"{name} is missing")
    return value


def pmid_list(args, name, most):
    raw = args.get(name)
    found = re.findall(r"\d+", " ".join(map(str, raw)) if isinstance(raw, list) else str(raw or ""))
    if not found:
        raise Failed(f"{name} is missing")
    if len(found) > most:
        raise Failed(f"at most {most} PMIDs per call")
    return list(dict.fromkeys(found))


def progress(total, offset, got, step):
    end = offset + got
    return "This is the end of the result." if end >= total else f"NOT COMPLETE: records {end + 1} to {total} are not read yet; go on with {step}={end}."


# ----------------------------------------------------------------------------- the tools
def pubmed_search(args, turns, record):
    query, offset = words(args, "query"), number(args, "offset", 0, 9998)
    most = number(args, "max_results", PUBMED_PAGE, PUBMED_PAGE) or PUBMED_PAGE
    dates = {k: str(args[k]).replace("-", "/") for k in ("date_from", "date_to") if args.get(k)}
    span = {"datetype": "pdat", "mindate": dates.get("date_from", "1700"), "maxdate": dates.get("date_to", "3000")} if dates else {}
    entry = dict({"database": "PubMed", "tool": "search", "query": query, "offset": offset}, **dates)
    try:
        sort = {"pub_date": "pub_date", "author": "Author", "title": "title"}.get(args.get("sort"), "relevance")
        d = eutils(turns, "esearch", term=query, retmax=most, retstart=offset, sort=sort, retmode="json", **span)["esearchresult"]
        total, ids = int(d.get("count") or 0), list(d.get("idlist") or [])
        records = summaries(turns, ids)
    except Failed as e:
        record.write(dict(entry, error=str(e)))
        raise
    record.write(dict(entry, total=total, ids=ids), records)
    notes = [f"PubMed did not find these words: {', '.join(v)}" for k, v in (d.get("errorlist") or {}).items() if v]
    notes += [f"PubMed notes ({k}): {', '.join(v)}" for k, v in (d.get("warninglist") or {}).items() if v and k != "outputmessages"]
    head = f"PubMed: {total} records for {query!r}" + (f", {dates.get('date_from', '')} to {dates.get('date_to', '')}" if dates else "")
    if not ids:
        return "\n".join([head + (". No records." if not total else f"; none from offset {offset}."), *notes])
    if total > 9999:
        notes.append("PubMed gives out the first 9,999 records of a query only: split it with date_from and date_to, or narrow it.")
    return "\n".join([f"{head}; records {offset + 1} to {offset + len(ids)}. {progress(total, offset, len(ids), 'offset')}", *notes, "",
                      listing(record, records, offset + 1, args.get("show_all"))])


def pubmed_get_article(args, turns, record):
    ids = pmid_list(args, "pmid", 50)
    raw = eutils(turns, "efetch", id=",".join(ids), retmode="xml")
    try:
        found = [a for a in map(article, ET.fromstring(raw).findall("PubmedArticle")) if a]
    except ET.ParseError:
        raise Failed("PubMed answered with something that is no article")
    missing = [p for p in ids if not any(a.startswith(f"PMID: {p}\n") for a in found)]
    return "\n\n".join(found + ([f"Not found in PubMed as articles: {', '.join(missing)}"] if missing else []))


LINKS = {"similar": "pubmed_pubmed", "references": "pubmed_pubmed_refs", "cited_by": "pubmed_pubmed_citedin"}


def pubmed_related(args, turns, record):
    seeds, kind = pmid_list(args, "pmids", 10), str(args.get("kind") or "similar")
    if kind not in LINKS:
        raise Failed("kind is one of " + ", ".join(LINKS))
    offset, most = number(args, "offset", 0, 100000), number(args, "max_results", PUBMED_PAGE, PUBMED_PAGE) or PUBMED_PAGE
    entry = {"database": "PubMed", "tool": "related", "kind": kind, "seeds": seeds, "offset": offset}
    try:
        d = eutils(turns, "elink", dbfrom="pubmed", id=",".join(seeds), linkname=LINKS[kind], retmode="json",
                   cmd="neighbor_score" if kind == "similar" else "neighbor")
        score = {}
        for s in d.get("linksets") or []:
            for b in s.get("linksetdbs") or []:
                if b.get("linkname") == LINKS[kind]:
                    for x in b.get("links") or []:
                        p, v = (str(x.get("id")), int(x.get("score") or 0)) if isinstance(x, dict) else (str(x), 0)
                        score[p] = max(score.get(p, 0), v)
        ids = [p for p in sorted(score, key=lambda p: -score[p]) if p not in seeds]
        part = ids[offset:offset + most]
        records = summaries(turns, part)
    except Failed as e:
        record.write(dict(entry, error=str(e)))
        raise
    record.write(dict(entry, total=len(ids), ids=part), records)
    head = f"PubMed: {len(ids)} records ({kind.replace('_', ' ')}) for {len(seeds)} article(s)"
    if not part:
        return head + (". PubMed holds a reference list only for part of its articles; crossref_get_work shows the one the publisher gave." if kind == "references" else ".")
    return f"{head}; {offset + 1} to {offset + len(part)}. {progress(len(ids), offset, len(part), 'offset')}\n\n" + listing(record, records, offset + 1, args.get("show_all"))


def crossref_get(turns, url):
    try:
        return json.loads(fetch(turns, url))["message"]
    except (ValueError, KeyError, TypeError):
        raise Failed("Crossref answered with something that is no result")


def crossref_record(w):
    a = (w.get("author") or [{}])[0]
    date = ((w.get("issued") or {}).get("date-parts") or [[None]])[0]
    return {"database": "Crossref", "pmid": "", "doi": w.get("DOI", ""), "year": str(date[0] or "") if date else "",
            "first_author": a.get("family") or a.get("name") or "", "source": html.unescape((w.get("container-title") or [""])[0]),
            "title": html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", (w.get("title") or ["(no title)"])[0]))).strip(),
            "note": ", ".join(x for x in (w.get("type") if w.get("type") != "journal-article" else "", "abstract" if w.get("abstract") else "") if x)}


def crossref_search(args, turns, record):
    query, offset = words(args, "query"), number(args, "offset", 0, 9900)
    rows, flt = number(args, "rows", CROSSREF_PAGE, CROSSREF_PAGE) or CROSSREF_PAGE, str(args.get("filter") or "").strip()
    order = {"published": ("published", "asc"), "published-desc": ("published", "desc"), "updated": ("updated", "desc")}.get(args.get("sort"), ("relevance", "desc"))
    params = {"query": query, "rows": rows, "offset": offset, "sort": order[0], "order": order[1],
              "select": "DOI,title,author,container-title,issued,type,abstract"}
    if flt:
        params["filter"] = flt
    entry = {"database": "Crossref", "tool": "search", "query": query, "filter": flt, "sort": order[0], "offset": offset}
    try:
        m = crossref_get(turns, CROSSREF + "?" + urllib.parse.urlencode(params))
        records = [crossref_record(w) for w in m.get("items") or []]
    except Failed as e:
        record.write(dict(entry, error=str(e)))
        raise
    total = int(m.get("total-results") or 0)
    record.write(dict(entry, total=total, ids=[r["doi"].lower() for r in records]), records)
    head = f"Crossref: {query!r}" + (f", {flt}" if flt else "") + f"; records {offset + 1} to {offset + len(records)} by {order[0]} (of {total} that share a word with the query, which says nothing about their relevance)."
    return head + "\n\n" + listing(record, records, offset + 1, args.get("show_all"))


def crossref_get_work(args, turns, record):
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", words(args, "doi"), flags=re.I)
    w = crossref_get(turns, CROSSREF + "/" + urllib.parse.quote(doi, safe=""))
    r = crossref_record(w)
    # an article reached by its DOI only (from a reference list, for example) is a record found, too
    record.write({"database": "Crossref", "tool": "work", "kind": "look-up", "seeds": [doi], "ids": [r["doi"].lower()]}, [r])
    authors = ", ".join(" ".join(x for x in (a.get("given"), a.get("family") or a.get("name")) if x) for a in w.get("author") or [])
    abstract = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", w.get("abstract") or "")).strip()
    notices = [f"{u.get('type')}: {u.get('DOI')}" for u in (w.get("update-to") or []) + (w.get("updated-by") or [])]
    refs = [" | ".join(str(x) for x in (f.get("author"), f.get("year"), f.get("article-title") or f.get("volume-title") or f.get("unstructured"),
                                        f.get("journal-title"), f.get("DOI") and "doi:" + f["DOI"]) if x) for f in w.get("reference") or []]
    lines = [f"DOI: {r['doi']}", f"Title: {r['title']}", f"Authors: {authors or 'none given'}",
             f"Journal: {r['source']}; {r['year']}; {w.get('volume', '')}({w.get('issue', '')}): {w.get('page', '')}", f"Type: {w.get('type', '')}; publisher: {w.get('publisher', '')}",
             f"Notices: {'; '.join(notices)}" if notices else "", "Abstract: " + (abstract or "none in Crossref"),
             f"References given by the publisher ({len(refs)}):" if refs else "References: none given by the publisher"]
    return "\n".join([x for x in lines if x] + [f"{i}. {x}" for i, x in enumerate(refs, 1)])


def schema(required, **props):
    return {"type": "object", "properties": props, "required": required}


S, N, B = (lambda d: {"type": "string", "description": d}), (lambda d: {"type": "number", "description": d}), (lambda d: {"type": "boolean", "description": d})
ALL = B("List also the records this session was shown before (default: they are only counted)")
TOOLS = {
    "pubmed-search": {
        "pubmed_search": (pubmed_search, "Search PubMed. Returns up to 200 records per call and says how many there are; read the rest with offset, until it says that this is the end of the result. "
                          "Records already listed in this session are counted, not repeated. An article is found by its DOI with \"<doi>\"[AID].",
                          schema(["query"], query=S("PubMed query, with field tags and Boolean operators"), max_results=N("Records per call, at most 200 (default 200)"),
                                 offset=N("First record to return, counted from 0 (default 0)"), date_from=S("Earliest publication date: YYYY or YYYY/MM/DD"), date_to=S("Latest publication date"),
                                 sort=dict(S("Order, default relevance"), enum=["relevance", "pub_date", "author", "title"]), show_all=ALL)),
        "pubmed_get_article": (pubmed_get_article, "Abstract, MeSH headings, publication types, identifiers and retraction notices of PubMed articles, up to 50 in one call.",
                               schema(["pmid"], pmid=S("One PMID, or up to 50 separated by commas"))),
        "pubmed_related": (pubmed_related, "Follow articles in PubMed: the articles similar to them, their references, or the articles that cite them.",
                           schema(["pmids"], pmids=S("Up to 10 PMIDs, separated by commas"), kind=dict(S("What to follow (default similar)"), enum=list(LINKS)),
                                  max_results=N("Records per call, at most 200 (default 200)"), offset=N("First record to return, counted from 0"), show_all=ALL)),
    },
    "crossref-search": {
        "crossref_search": (crossref_search, "Search Crossref by free text, 100 records per call, the most relevant first; read further with offset. There are no field tags and no Boolean operators: breadth comes from different wordings.",
                            schema(["query"], query=S("Free text"), rows=N("Records per call, at most 100 (default 100)"), offset=N("First record to return, counted from 0 (default 0)"),
                                   sort=dict(S("Order, default relevance. The other orders list every work that shares any word with the query, by date: nearly all unrelated. To see old or new works, keep relevance and set a date filter"), enum=["relevance", "published", "published-desc", "updated"]),
                                   filter=S("Crossref filters separated by commas, e.g. until-pub-date:1995-12-31 or from-pub-date:2021,type:journal-article"), show_all=ALL)),
        "crossref_get_work": (crossref_get_work, "One work by DOI: metadata, abstract, notices such as a retraction, and the reference list the publisher gave.", schema(["doi"], doi=S("DOI"))),
    },
}


# ----------------------------------------------------------------------------- the protocol (MCP over standard input and output)
def serve(name):
    tools = TOOLS[name]
    turns = G.Turns(name, float(os.environ.get("EFLM_SEARCH_GAP") or G.GAP[name]))
    record, out = Record(os.environ.get("EFLM_SEARCH_RUN")), threading.Lock()

    def send(message):
        with out:
            sys.stdout.write(json.dumps(dict({"jsonrpc": "2.0"}, **message), ensure_ascii=False) + "\n")
            sys.stdout.flush()

    def call(mid, params):
        tool, failed = tools.get(params.get("name")), False
        try:
            text = tool[0](params.get("arguments") or {}, turns, record) if tool else f"Unknown tool: {params.get('name')}"
            failed = not tool
        except Failed as e:
            text, failed = f"Error: {e}. Nothing was read by this call; make it again, it does not count as done.", True
        except Exception as e:  # noqa: BLE001 - one odd record must not end the server of a session
            text, failed = f"Error: {type(e).__name__}: {e}. Nothing was read by this call.", True
        send({"id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": failed}})

    with ThreadPoolExecutor(8) as pool:
        for line in sys.stdin:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            method, mid = m.get("method"), m.get("id")
            if mid is None:
                continue                              # a notification
            if method == "initialize":
                send({"id": mid, "result": {"protocolVersion": (m.get("params") or {}).get("protocolVersion") or "2025-06-18", "capabilities": {"tools": {}},
                                            "serverInfo": {"name": name, "version": "1.0"}}})
            elif method == "tools/list":
                send({"id": mid, "result": {"tools": [{"name": k, "description": d, "inputSchema": s} for k, (_, d, s) in tools.items()]}})
            elif method == "tools/call":
                pool.submit(call, mid, m.get("params") or {})
            elif method == "ping":
                send({"id": mid, "result": {}})
            else:
                send({"id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}})


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in TOOLS:
        sys.exit("usage: search_server.py <" + "|".join(TOOLS) + ">")
    serve(sys.argv[1])
