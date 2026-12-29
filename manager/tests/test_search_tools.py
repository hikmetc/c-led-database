#!/usr/bin/env python3
"""The search tools of the sessions (manager/search_server.py), against a stand-in for PubMed and
Crossref, and the check that a search is complete (manager/search_check.py, through the guard).
No network."""
import csv, http.server, json, os, re, subprocess, sys, tempfile, threading, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import search_check as SC  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


class Databases(http.server.BaseHTTPRequestHandler):
    """PubMed: a query "<name> <total>" finds the PMIDs 1..total. Crossref: always 500 works."""
    asked = {}

    def log_message(self, *a):
        pass

    def answer(self, body, code=200):
        body = body if isinstance(body, bytes) else (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        q = dict(urllib.parse.parse_qsl(self.rfile.read(int(self.headers["Content-Length"])).decode()))
        if self.path.endswith("esearch.fcgi"):
            total, at, most = int(q["term"].split()[-1]), int(q["retstart"]), int(q["retmax"])
            return self.answer({"esearchresult": {"count": str(total), "idlist": [str(i) for i in range(1, total + 1)][at:at + most]}})
        ids = q["id"].split(",")
        if self.path.endswith("esummary.fcgi"):
            return self.answer({"result": {i: {"pubdate": "1979 Jan", "source": "Clin Chem", "title": f"Title {i}", "authors": [{"name": "Doe J"}], "pubtype": ["Letter"],
                                               "articleids": [{"idtype": "doi", "value": f"10.1/{i}"}]} for i in ids}})
        if self.path.endswith("elink.fcgi"):
            links = [{"id": str(900 + i), "score": i} for i in range(3)] if q["cmd"] == "neighbor_score" else ["7", "8"]
            return self.answer({"linksets": [{"linksetdbs": [{"linkname": q["linkname"], "links": links}, {"linkname": "pubmed_pubmed_other", "links": ["5"]}]}]})
        self.answer("<PubmedArticleSet>" + "".join(f"""<PubmedArticle><MedlineCitation><PMID>{i}</PMID><Article><Journal><Title>J</Title><JournalIssue><Volume>5</Volume>
          <PubDate><Year>1979</Year></PubDate></JournalIssue></Journal><ArticleTitle>Effect of <i>heparin</i></ArticleTitle><Abstract><AbstractText Label="RESULTS">Lithium rose by 5 %.</AbstractText></Abstract>
          </Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="pubmed">{i}</ArticleId></ArticleIdList>
          <ReferenceList><Reference><ArticleIdList><ArticleId IdType="doi">10.9/other</ArticleId></ArticleIdList></Reference></ReferenceList></PubmedData></PubmedArticle>""" for i in ids if i != "404") + "</PubmedArticleSet>")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if not q:
            return self.answer({"message": {"DOI": "10.1/x", "title": ["T"], "reference": [{"author": "Roe", "year": "1970", "article-title": "Old work"}]}})
        k = q["query"]
        Databases.asked[k] = Databases.asked.get(k, 0) + 1
        if k == "down" or (k == "busy" and Databases.asked[k] < 3):
            return self.answer("no", 503 if Databases.asked[k] % 2 else 429)
        at = int(q["offset"])
        # work 1 has the DOI of PubMed record 1
        self.answer({"message": {"total-results": 500, "items": [{"DOI": "10.1/1" if i == 1 else f"10.2/{k.replace(' ', '')}.{i}", "title": [f"W {i}"], "type": "journal-article",
                                                                  "issued": {"date-parts": [[None]]}} for i in range(at, min(500, at + int(q["rows"])))]}})


class Server:
    def __init__(self, name, env):
        self.p = subprocess.Popen([sys.executable, os.path.join(HERE, "..", "search_server.py"), name], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, text=True)
        self.i = 0

    def ask(self, method, params=None):
        self.i += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.i, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())["result"]

    def call(self, tool, **args):
        r = self.ask("tools/call", {"name": tool, "arguments": args})
        return r["content"][0]["text"], r["isError"]

    def close(self):
        self.p.stdin.close()
        return self.p.wait(10)


web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Databases)
threading.Thread(target=web.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{web.server_port}"

with tempfile.TemporaryDirectory() as top:
    archive = os.path.join(os.path.realpath(top), "archive")
    run = os.path.join(archive, "topic", "run1")
    os.makedirs(run)
    os.makedirs(os.path.join(archive, "_system", "tools"))
    open(os.path.join(archive, "_system", "tools", "literature_archive.py"), "w").write("print('RAN')\n")
    params = os.path.join(run, "00_parameters.json")
    json.dump({"run_id": "r1", "stages": {"screening": {"status": "pending"}}}, open(params, "w"))
    env = dict(os.environ, EFLM_EUTILS_URL=base, EFLM_CROSSREF_URL=base + "/works", EFLM_SEARCH_GATE=os.path.join(top, "gate"), EFLM_SEARCH_GAP="0.001",
               EFLM_SEARCH_PAUSES="0.01,0.01,0.01", EFLM_SEARCH_RUN=run)
    screening = os.path.join(run, "01_screening")

    def guard(*args):
        r = subprocess.run([sys.executable, os.path.join(HERE, "..", "archive_guard.py"), archive, "--run", "topic/run1", *args], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr
    close = ("update-params", "--run-dir", run, "--json", '{"stages": {"screening": {"status": "completed"}}}')
    ok(guard(*close) == (0, "RAN\n"), "a run whose searches were not recorded is not held up")

    SC.begin(run)
    ok("PubMed: 0 different" in guard(*close)[1], "a session whose searches left no record is held up")
    pm, cr = Server("pubmed-search", env), Server("crossref-search", env)
    ok(pm.ask("initialize", {"protocolVersion": "2025-03-26"})["protocolVersion"] == "2025-03-26", "the server answers in the protocol version it is asked in")
    import discovery as DV, server as SV  # noqa: E402,E401
    offered = {f"mcp__{s}__{t['name']}" for s, x in (("led-pubmed", pm), ("led-crossref", cr)) for t in x.ask("tools/list")["tools"]}
    for tools in (SV.RESEARCH_TOOLS, DV.TOOLS):
        ok({t for t in tools if t.startswith("mcp__")} == offered, "the sessions may use exactly the tools the servers offer")

    text, bad = pm.call("pubmed_search", query="lithium 250")
    ok(not bad and "250 records" in text and "records 201 to 250 are not read yet" in text and "PMID 200 | 1979 | Doe J | Clin Chem | Title 200 | doi:10.1/200 | Letter" in text, "200 records come at once, and the rest is announced")
    text, _ = pm.call("pubmed_search", query="lithium 250", offset=200)
    ok("PMID 201 " in text and "PMID 200 " not in text and "end of the result" in text, "the rest is read with offset")
    text, _ = pm.call("pubmed_search", query="heparin 252")
    ok("(200 further records" in text and "PMID" not in text, "records seen before are counted, not repeated")
    ok("PMID 4 " in pm.call("pubmed_search", query="heparin 4")[0], "a look-up of a few articles always lists them")
    ok("PMID 7 " in pm.call("pubmed_search", query="heparin 10", show_all=True)[0], "...unless they are asked for")
    text, _ = pm.call("pubmed_get_article", pmid="3, 4, 404")
    ok("DOI: none in PubMed" in text and "Effect of heparin" in text and "RESULTS: Lithium rose by 5 %." in text and "Not found in PubMed as articles: 404" in text and "10.9/other" not in text,
       "abstracts are read together, and the DOI of a reference is never taken for the article's own")
    text, _ = pm.call("pubmed_related", pmids="1,2")
    ok(text.index("PMID 902") < text.index("PMID 900") and "PMID 5 " not in text, "similar articles come nearest first, and no other links")
    ok(pm.call("pubmed_search")[1] and pm.call("pubmed_related", pmids="1", kind="x")[1] and pm.call("nothing")[1], "a wrong call is an error, and the server goes on")
    text, bad = cr.call("crossref_search", query="busy")
    ok(not bad and "records 1 to 100" in text and "doi:10.2/busy.99" in text and Databases.asked["busy"] == 3, "a refused Crossref search is made again")
    text, bad = cr.call("crossref_search", query="down")
    ok(bad and "does not count as done" in text and Databases.asked["down"] == 4, "a search that stays without an answer is an error, not an empty result")
    ok("Roe | 1970 | Old work" in cr.call("crossref_get_work", doi="https://doi.org/10.1/x")[0], "the reference list of the publisher is shown")

    found = list(csv.DictReader(open(os.path.join(screening, "found_records.csv"), encoding="utf-8")))
    keys = [r["pmid"] or r["doi"] for r in found]
    ok("10.1/x" in keys, "an article reached by its DOI only is written down as found")
    ok(len(keys) == len(set(keys)) == 253 - 0 + 99 + 1, f"every record found is written down once, also one found in both databases ({len(keys)})")

    code, out = guard(*close)
    ok(code != 0 and "RAN" not in out, "a screening with gaps cannot be closed")
    for gap in ("PubMed: 4 different queries", "52 of 252 records of this query were not read: heparin 252", "Crossref: 1 different queries", "until-pub-date", "from-pub-date", "The screening log has 0 lines"):
        ok(gap in out, f"the session is told: {gap}")
    ok(guard("queue", "--run-dir", run)[0] != 0, "nor can its downloads be queued")
    json.dump({"stages": {"screening": {"status": "completed"}}}, open(os.path.join(run, "p.json"), "w"))
    ok(guard("update-params", "--run-dir", run, "--json-file", "p.json")[0] != 0, "...also when the change comes from a file")
    ok(guard("update-params", "--run-dir", run, "--json", '{"stages": {"screening": {"status": "pending"}}}')[0] == 0 and guard("report", "--run-dir", run)[0] == 0,
       "a session that cannot finish the search can still say so")

    pm.call("pubmed_search", query="heparin 252", offset=200)
    for q in ("a 1", "b 2"):
        pm.call("pubmed_search", query=q)
    pm.call("pubmed_search", query="battery 5000")
    for i in range(5):
        cr.call("crossref_search", query=f"q{i}")
    cr.call("crossref_search", query="q0", filter="until-pub-date:1995-12-31", sort="published")
    ok("until-pub-date" in guard("search-check")[1], "a Crossref query sorted by date does not count")
    cr.call("crossref_search", query="q0", filter="until-pub-date:1995-12-31")
    cr.call("crossref_search", query="q0", filter="from-pub-date:2021", rows=50)
    code, out = guard("search-check")
    ok(code == 0 and "4800 of 5000" in out and "7 different queries were read with 100 records" in out and "(1 more were read only in part)" in out and "PubMed: 7 different" not in out,
       "half a page does not count as a query read, and an unread broad query is named")
    cr.call("crossref_search", query="q0", filter="from-pub-date:2021", rows=50, offset=50)

    def log_of(rows):
        with open(os.path.join(screening, "r1_screening_log.csv"), "w", newline="") as fh:
            csv.writer(fh).writerows([["PMID", "Decision"], *[[i, "exclude"] for i in range(rows)]])
    log_of(len(SC.table(os.path.join(screening, "found_records.csv"))))
    with open(os.path.join(screening, "r1_shortlist.csv"), "w") as fh:
        fh.write("Citation,DOI,PMID\nA,10.1/1,1\nB,10.1/3,3\nC,10.5/c,\n")
    code, out = guard("search-check")
    ok("Similar articles were not followed for 1 shortlisted article(s): PMID 3" in out and "References were not followed for 2" in out, "every shortlisted article is followed")
    pm.call("pubmed_related", pmids="3")
    pm.call("pubmed_related", pmids="1,3", kind="references")
    closing = lambda **more: ("update-params", "--run-dir", run, "--json", json.dumps({"stages": {"screening": dict({"status": "completed"}, **more)}}))
    ok(guard(*closing())[1].count("\n- ") == 1, "only the broad query is left")
    ok(guard(*closing(search_gaps=[{"query": "battery 5000", "why": ""}]))[0] != 0, "a broad query needs a reason")
    ok(guard(*closing(search_gaps=[{"query": "Battery  5000", "why": "read as a 1 and b 2"}])) == (0, "RAN\n"), "with one, a complete search is accepted")
    json.dump({"run_id": "r1", "stages": {"screening": {"status": "completed"}}}, open(params, "w"))
    os.remove(os.path.join(screening, "r1_screening_log.csv"))
    ok(guard(*close)[0] == 0 and guard("queue", "--run-dir", run)[0] == 0, "a screening closed before is not opened again")

    with open(os.path.join(screening, "r1_shortlist_v2.csv"), "w") as fh:
        fh.write("Citation,DOI,PMID\n")
    later = os.path.getmtime(os.path.join(screening, "r1_shortlist.csv")) + 5
    os.utime(os.path.join(screening, "r1_shortlist_v2.csv"), (later, later))
    ok(not [g for g in SC.gaps(run) if "followed" in g], "an empty shortlist needs one look at similar articles, and it was made")
    open(os.path.join(screening, "searches.jsonl"), "a").write('{"cut off')
    ok(SC.searches(run) and re.match(r"7 PubMed queries, 9 Crossref queries, 3 look-ups", SC.summary(run)), "a line cut off in the record is passed over")
    ok(pm.close() == 0 and cr.close() == 0, "the servers end with the session")
print(f"search tool checks: all {n} passed")
