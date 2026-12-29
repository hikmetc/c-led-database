#!/usr/bin/env python3
"""Local back end of the database manager (a desktop app for the maintainer).

It serves the interface in manager/ui/ on 127.0.0.1 and does the work the interface asks for:
showing what the database holds on this Mac, on GitHub and on the website, importing runs of
the literature archive, changing or deleting evidence, and publishing.

Rules it enforces
  - Nothing changes without a plan. Every change is first described (`/api/plan`); it is carried
    out only when the same plan is confirmed (`/api/apply` with the plan's token).
  - A change is a transaction: edit, rebuild, validate, audit, commit locally. If any step fails,
    every file is restored to the last commit.
  - A local commit is the local backup. GitHub and the website change only on "publish" (a push),
    which is a separate, confirmed step.
  - Only the Python standard library is used; the build itself needs pyarrow (the project venv).

Run:  .venv/bin/python manager/server.py            (prints the address to open)
"""
import argparse, gzip, collections, concurrent.futures, csv, datetime, difflib, glob, http.server, importlib.util, io, json, os, re, secrets, shutil
import fcntl, hashlib, signal, subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UI = os.path.join(HERE, "ui")
SCRIPTS = os.path.join(ROOT, "scripts")
PY = sys.executable
CONFIG_DIR = os.environ.get("MANAGER_CONFIG_DIR") or os.path.expanduser("~/Library/Application Support/EFLM-LED-Manager")
CONFIG = os.path.join(CONFIG_DIR, "config.json")
BUILD_ENV = dict(os.environ, CLED_ROOT=ROOT, CLED_REQUIRE_PARQUET="1", CLED_DISTRIBUTION="1")
csv.field_size_limit(10 ** 7)
NOT_REPORTED = "not reported in the information source"

spec = importlib.util.spec_from_file_location("cled_import_archive", os.path.join(SCRIPTS, "import_archive.py"))
IA = importlib.util.module_from_spec(spec)
spec.loader.exec_module(IA)
spec = importlib.util.spec_from_file_location("cled_parquet_export", os.path.join(SCRIPTS, "parquet_export.py"))
PX = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PX)                       # the units an absolute APS can be given in, and the default APS of an analyte
spec = importlib.util.spec_from_file_location("cled_rowids", os.path.join(SCRIPTS, "rowids.py"))
RIDS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(RIDS)                     # permanent row ids, from the ledger meta/row_ids.csv
spec = importlib.util.spec_from_file_location("cled_screening", os.path.join(SCRIPTS, "screening.py"))
SC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(SC)
import textrules as TR  # noqa: E402  (loaded with the importer: which cells the build can read)
sys.path.insert(0, HERE)
import newrows as NR  # noqa: E402  (what a run has that the database does not)
import discovery as DV  # noqa: E402  (literature screening: which things interfere with an analyte)
import autocontinue as AC  # noqa: E402  (when the manager continues a research run by itself)
import search_check as SEARCH  # noqa: E402  (whether the literature search of a run is complete)
import skill_rules as SKR  # noqa: E402  (the database's inclusion rules, added to the manager's copy of the skills)


class Problem(Exception):
    """Something the user has to know about; shown as it is."""


DV.Problem = Problem


# ----------------------------------------------------------------------------- small helpers
def sh(cmd, check=True, env=None, timeout=None):
    r = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, env=env, timeout=timeout)
    if check and r.returncode != 0:
        raise Problem(f"{' '.join(cmd[:3])} failed: {(r.stderr or r.stdout).strip()[-600:]}")
    return r


MANAGER_LOG = os.path.join(CONFIG_DIR, "manager.log")
BACKGROUND = {}                                     # what went wrong in the background and has not worked since: {where: {"text", "at"}}


def note(text):
    """One line in the manager's own log (kept small: two files of at most 256 KB)."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        if os.path.exists(MANAGER_LOG) and os.path.getsize(MANAGER_LOG) > 256 * 1024:
            os.replace(MANAGER_LOG, MANAGER_LOG + ".1")
        with open(MANAGER_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.datetime.now().astimezone().isoformat(timespec='seconds')}  {text}\n")
    except OSError:
        pass


def note_error(where, e):
    """An error nobody is waiting for: it is shown in the Research section and kept in the log."""
    text = str(e) if isinstance(e, (Problem, IA.Stop)) else f"{type(e).__name__}: {e}"
    if BACKGROUND.get(where, {}).get("text") != text:
        note(f"{where}: {text}")
    BACKGROUND[where] = {"text": text, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}


def git(*args, check=True):
    return sh(["git", *args], check=check).stdout


def reveal(path):
    """Show a file or folder in the Finder (not during the tests)."""
    if not os.environ.get("MANAGER_NO_REVEAL"):
        subprocess.Popen(["open", "-R", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def load_config():
    cfg = {"archive": os.path.expanduser("~/Desktop/Literature_Archive")}
    try:
        cfg.update(json.load(open(CONFIG, encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    json.dump(cfg, open(CONFIG, "w", encoding="utf-8"), indent=2)


def remote():
    """(owner, repo) of origin on GitHub, or (None, None)."""
    m = re.search(r"github\.com[:/]([^/]+)/([^/.\s]+)", git("remote", "get-url", "origin", check=False))
    return m.groups() if m else (None, None)


def header():
    return [r["column"] for r in csv.DictReader(open(os.path.join(ROOT, "meta", "data_dictionary.csv"), encoding="utf-8"))]


def read_csv_text(text):
    return list(csv.reader(io.StringIO(text, newline="")))


def read_table_file(path):
    raw = open(path, "rb").read()
    text = raw.decode("utf-8-sig")
    rows = read_csv_text(text)
    out = io.StringIO(newline="")
    csv.writer(out).writerows(rows)
    return rows, out.getvalue().encode("utf-8") == raw     # rows, "rewriting keeps every byte"


def table_row_ids(prefix, file, rows):
    """The permanent id of every data row of a table (rows[0] is the header), as the ledger
    gives it. A row the ledger does not know yet (added since the last build) has ''."""
    n = len(rows[0])
    real = [tuple((list(r) + [""] * n)[:n]) for r in rows[1:] if any((v or "").strip() for v in r)]
    ids = iter(RIDS.assign(RIDS.load(os.path.join(ROOT, "meta", "row_ids.csv")), prefix, os.path.splitext(file)[0], real, "", write=False))
    return [next(ids) if any((v or "").strip() for v in r) else "" for r in rows[1:]]


def record_in_ledger(prefix, file, before, deleted=(), corrected=()):
    """Tell the ledger of permanent row ids exactly what an operation does, instead of leaving it
    to the build to recognise: the ids of the deleted rows are retired (never offered again, so
    a row added in the same step cannot take one over), and a corrected row keeps its id.
    before: the table as it was (rows[0] the header); deleted: 1-based data rows; corrected:
    {1-based data row: its new cells}."""
    ids = table_row_ids(prefix, file, before)
    path = os.path.join(ROOT, "meta", "row_ids.csv")
    ledger = RIDS.load(path)
    n = len(before[0])
    gone = [ids[i - 1] for i in deleted if 1 <= i <= len(ids) and ids[i - 1]]
    RIDS.retire(ledger, gone, datetime.date.today().isoformat())
    for i, cells in dict(corrected).items():
        if 1 <= i <= len(ids) and ids[i - 1] and ids[i - 1] not in gone:
            RIDS.correct(ledger, ids[i - 1], tuple((list(cells) + [""] * n)[:n]))
    RIDS.save(path, ledger)


def write_table_file(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(rows)


def table_path(analyte, file):
    R = IA.load_registry()
    if analyte not in R.ANALYTES or file not in R.TABLE_MAP.get(analyte, {}):
        raise Problem(f"unknown table: {analyte}/{file}")
    return os.path.join(ROOT, analyte, "database", file)


def index_rows(text):
    """meta/file_index.csv -> {(analyte_folder, file): rows}"""
    return {(r["analyte_folder"], r["source_file"]): int(r["data_rows"]) for r in csv.DictReader(io.StringIO(text))}


def clip(s, n=140):
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


# ----------------------------------------------------------------------------- state
_fetch = {"at": 0.0, "ok": False}


def fetch_origin(force=False):
    if force or time.time() - _fetch["at"] > 45:
        try:
            _fetch["ok"] = sh(["git", "fetch", "-q", "origin"], check=False, timeout=25).returncode == 0
        except subprocess.TimeoutExpired:
            _fetch["ok"] = False
        _fetch["at"] = time.time()
    return _fetch["ok"]


def head_info(ref):
    out = git("log", "-1", "--format=%h%x1f%s%x1f%cI", ref, check=False).strip().split("\x1f")
    return {"sha": out[0], "subject": out[1], "date": out[2]} if len(out) == 3 else None


def summarize_index(idx):
    return {"rows": sum(idx.values()), "tables": len(idx), "analytes": len({a for a, _ in idx})}


def program_print():
    """A fingerprint of the manager's own program files, as they are on disk now."""
    h = hashlib.sha256()
    files = glob.glob(os.path.join(HERE, "*.py")) + glob.glob(os.path.join(UI, "*")) + [
        os.path.join(SCRIPTS, f) for f in ("import_archive.py", "screening.py", "rowids.py", "parquet_export.py", "textrules.py")]
    for f in sorted(files):
        try:
            h.update(os.path.basename(f).encode() + open(f, "rb").read())
        except OSError:
            pass
    return h.hexdigest()


IN_APP = os.environ.get("__CFBundleIdentifier") == "local.laboratory-error-database.manager"      # the app starts this back end again when it ends
PROGRAM = program_print()                           # what this back end was started from


def website_state(owner, repo):
    """What the website shows now, and its last build. The two questions are asked side by side."""
    if not owner:
        return {"reachable": False}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        run = pool.submit(last_website_run)
        out = website_data(owner, repo)
        if run.result():
            out["last_run"] = run.result()
    return out


def last_website_run():
    if not shutil.which("gh"):
        return None
    try:
        r = sh(["gh", "run", "list", "--workflow", "pages.yml", "--limit", "1", "--json", "status,conclusion,headSha,url,createdAt"], check=False, timeout=12)
        return (json.loads(r.stdout or "[]") or [None])[0]
    except (ValueError, subprocess.TimeoutExpired, OSError):
        return None


def website_data(owner, repo):
    url = f"https://{owner}.github.io/{repo}/"
    out = {"url": url, "reachable": False}
    try:
        with urllib.request.urlopen(url + "data/parquet/manifest.json", timeout=6) as r:
            man = json.load(r)
        out.update(reachable=True, rows=man.get("row_count"), analytes=len(man.get("files", {}).get("slim", {})),
                   by_analyte={k: v.get("rows") for k, v in man.get("files", {}).get("slim", {}).items()})
    except Exception:
        pass
    return out


_last_state = {}


def state(fresh=False, quick=False):
    """The three places. quick: only what this Mac knows by itself, at once (GitHub and the
    website as they were last seen); the interface asks for the rest right after."""
    if JOB["status"] == "running" and _last_state:
        return dict(_last_state, busy=JOB["id"], sessions=session_counts())
    if quick:
        return dict(_state(quick=True), checking=True)
    if fresh:
        _fetch["at"] = 0                # an explicit refresh asks GitHub again
    s = _state()
    _last_state.clear()
    _last_state.update(s)
    return s


def session_counts():
    return {"research": len(running_sessions()), "discovery": bool(DV.running()), "waiting": len(queue_load()), "needs_you": len(NEEDS_YOU)}


def _state(quick=False):
    owner, repo = remote()
    if quick:
        online, website = _fetch["ok"], _last_state.get("website") or {"reachable": None, "url": f"https://{owner}.github.io/{repo}/"}
    else:                                            # GitHub, the website and its last build: asked at the same time
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            site = pool.submit(website_state, owner, repo)
            online = fetch_origin()
            website = site.result()
    local_idx = index_rows(open(os.path.join(ROOT, "meta", "file_index.csv"), encoding="utf-8").read())
    gh_text = git("show", "origin/main:meta/file_index.csv", check=False)
    gh_idx = index_rows(gh_text) if gh_text else {}
    ahead = git("log", "--format=%h%x1f%s%x1f%cI", "origin/main..HEAD", check=False).strip()
    commits = [dict(zip(("sha", "subject", "date"), l.split("\x1f"))) for l in ahead.splitlines() if l]
    behind = int(git("rev-list", "--count", "HEAD..origin/main", check=False).strip() or 0)
    changed = []
    for line in git("diff", "--name-status", "origin/main", "HEAD", "--", "*/database/*.csv", check=False).splitlines():
        kind, path = line.split("\t", 1)[0], line.split("\t")[-1]
        a, f = path.split("/")[0], os.path.basename(path)
        changed.append({"analyte": a, "file": f, "kind": {"A": "new", "D": "deleted"}.get(kind[0], "changed"),
                        "local_rows": local_idx.get((a, f)), "github_rows": gh_idx.get((a, f))})
    cfg = load_config()
    return {
        "repo": ROOT, "archive": cfg["archive"], "archive_exists": os.path.isdir(cfg["archive"]),
        "repo_url": f"https://github.com/{owner}/{repo}" if owner else None,
        "online": online,
        "local": dict(summarize_index(local_idx), head=head_info("HEAD")),
        "github": dict(summarize_index(gh_idx), head=head_info("origin/main")),
        "website": website, "website_build": dict(WEBSITE) if WEBSITE else None,
        "outdated": program_print() != PROGRAM,
        "backups": backups(), "drafts": draft_list(), "can_restart": IN_APP,
        "unpublished": {"commits": commits, "tables": changed},
        "behind": behind,
        "uncommitted": IA.changed_files(),
        "interrupted": interrupted(),
        "busy_elsewhere": busy_elsewhere(),
        "sessions": session_counts(),
        "busy": JOB["id"] if JOB["status"] == "running" else None,
    }


def database():
    R = IA.load_registry()
    analytes = json.load(open(os.path.join(ROOT, "meta", "analytes.json"), encoding="utf-8"))
    local = list(csv.DictReader(open(os.path.join(ROOT, "meta", "file_index.csv"), encoding="utf-8")))
    gh_text = git("show", "origin/main:meta/file_index.csv", check=False)
    gh_idx = index_rows(gh_text) if gh_text else {}
    status = {}
    for line in git("diff", "--name-status", "origin/main", "HEAD", "--", "*/database/*.csv", check=False).splitlines():
        status[line.split("\t")[-1]] = {"A": "new", "D": "deleted"}.get(line[0], "changed")
    out = []
    for a in analytes:
        folder = a["analyte_folder"]
        tables = []
        for r in local:
            if r["analyte_folder"] != folder:
                continue
            f = r["source_file"]
            tables.append({"file": f, "interferent_id": r["default_interferent_id"], "interferent": r["default_interferent"],
                           "rows": int(r["data_rows"]), "github_rows": gh_idx.get((folder, f)),
                           "status": status.get(f"{folder}/database/{f}", "published"),
                           "multi": bool(R.OVERRIDES.get(folder, {}).get(f))})
        tables.sort(key=lambda t: t["interferent"].lower())
        used = collections.Counter(R.TABLE_MAP[folder].values())
        causes = [{"key": k, "name": v[0], "concept": v[1], "tables": used.get(k, 0)} for k, v in sorted(R.CANON[folder].items(), key=lambda x: x[1][0].lower())]
        reg = R.ANALYTES[folder]
        out.append({"folder": folder, "id": a["analyte_id"], "component": a["component"], "system": a["system"],
                    "unit": a["unit"], "aps": a["aps_percent"], "aps_text": aps_text(reg), "aps_kind": PX.default_aps(reg)[0],
                    "aps_absolute": reg.get("aps_absolute"), "aps_absolute_unit": reg.get("aps_absolute_unit", ""), "abs_unit": PX.reporting_unit(reg) or "",
                    "rows": a["evidence_rows"], "tables": tables, "causes": causes,
                    "kind_of_property": reg["kind_of_property"], "aps_note": reg.get("aps_note", ""), "synonyms": reg.get("synonyms", "")})
    return out


def table(analyte, file):
    path = table_path(analyte, file)
    rows, stable = read_table_file(path)
    prefix = IA.load_registry().ANALYTES[analyte]["prefix"]
    stem = os.path.splitext(file)[0]
    dictionary = json.load(open(os.path.join(ROOT, "meta", "data_dictionary.json"), encoding="utf-8"))
    return {"analyte": analyte, "file": file, "columns": rows[0], "rows": rows[1:],
            "row_ids": table_row_ids(prefix, file, rows), "draft": draft_load(analyte, file),
            "definitions": {d["column"]: d["definition"] for d in dictionary}, "byte_stable": stable}


# Changes made in a table that are not saved yet. They are kept here, so that leaving the table,
# quitting the app or a restart of the back end does not lose them.
DRAFTS = os.path.join(CONFIG_DIR, "drafts.json")
DRAFT_LOCK = threading.Lock()


def drafts():
    try:
        d = json.load(open(DRAFTS, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def file_print(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def draft_load(analyte, file):
    """The unsaved changes of this table; "stale" when the table changed since they were made
    (their row numbers no longer mean the same rows)."""
    d = drafts().get(f"{analyte}/{file}")
    return dict(d, stale=d.get("print") != file_print(table_path(analyte, file))) if isinstance(d, dict) else None


def draft_save(body):
    """Keep, or with nothing in it forget, the unsaved changes of a table."""
    path = table_path(body["analyte"], body["file"])
    new = {k: body.get(k) or [] for k in ("edits", "deletes", "adds")}
    with DRAFT_LOCK:
        d = drafts()
        d.pop(f"{body['analyte']}/{body['file']}", None)
        if any(new.values()):
            d[f"{body['analyte']}/{body['file']}"] = dict(new, print=file_print(path), at=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
        write_json(DRAFTS, d)


def draft_list():
    return [{"analyte": k.split("/")[0], "file": k.split("/", 1)[1], "n": sum(len(v.get(x) or []) for x in ("edits", "deletes", "adds")), "at": v.get("at")}
            for k, v in drafts().items() if "/" in k and os.path.exists(os.path.join(ROOT, k.split("/")[0], "database", k.split("/", 1)[1]))]


# ----------------------------------------------------------------------------- the archive
def left_out_rows(hdr):
    """Rows that were deliberately left out of a table: {table path: {row values}}.
    They come from the two archives the database keeps (rows without evidence, rejected rows)."""
    out = collections.defaultdict(collections.Counter)      # a multiset: a duplicate is left out once, its original stays
    for name in ("removed_rows.csv", "rejected_rows.csv"):
        p = os.path.join(ROOT, "meta", name)
        if os.path.exists(p):
            for r in csv.DictReader(open(p, encoding="utf-8", newline="")):
                out[r.get("source_file", "")][tuple((r.get(c) or "") for c in hdr)] += 1
    return out


def fulltext_rows(run_dir):
    """The archive's own record of every article of the run and what became of its full text."""
    try:
        rows = json.load(open(os.path.join(run_dir, "02_fulltext", "download_summary.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def fulltext_counts(run_dir):
    """How many full texts the run has, how many can be tried again (they have a DOI or a PMID),
    and how many arrived after its last table or report was written."""
    rows = fulltext_rows(run_dir)
    return {"total": len(rows), "downloaded": sum(r.get("status") == "downloaded" for r in rows),
            "missing": sum(r.get("status") != "downloaded" and bool(r.get("doi") or r.get("pmid")) for r in rows),
            "new": pdfs_after(os.path.join(run_dir, "02_fulltext", "pdf"), run_dir)}


def archive_runs():
    base = load_config()["archive"]
    if not os.path.isdir(base):
        return []
    hdr = header()
    known = (hdr, IA.load_registry(), left_out_rows(hdr), taken_load())
    runs = []
    for run_dir in sorted(glob.glob(os.path.join(base, "*__*", "*"))):
        if not os.path.isdir(os.path.join(run_dir, "04_extraction")):
            continue
        try:
            runs.append(archive_run(run_dir, *known))
        except Exception as e:                       # one damaged run folder must not hide all the others
            runs.append({"path": run_dir, "topic": os.path.basename(os.path.dirname(run_dir)), "run": os.path.basename(run_dir), "analyte": None,
                         "interferent": None, "aps": None, "created": None, "versions": 0, "run_id": None, "stages": {}, "fulltexts": {},
                         "status": "unreadable", "note": f"This run folder cannot be read ({type(e).__name__}: {clip(e, 120)})."})
    order = {"new": 0, "update": 1, "invalid": 2, "unreadable": 2, "no_table": 3, "no_evidence": 4, "rejected": 5, "imported": 6}
    runs.sort(key=lambda r: (order.get(r["status"], 9), r.get("created") or ""), reverse=False)
    return runs


def archive_run(run_dir, hdr, R, left_out, taken):
    """One run folder as "New from archive" lists it."""
    if True:
        ext = os.path.join(run_dir, "04_extraction")
        tables = sorted((f for f in glob.glob(os.path.join(ext, "*.csv")) if IA.version_of(os.path.basename(f))),
                        key=lambda f: IA.version_of(os.path.basename(f)))
        params = IA.read_params(run_dir)
        item = {"path": run_dir, "topic": os.path.basename(os.path.dirname(run_dir)), "run": os.path.basename(run_dir),
                "analyte": params.get("analyte"), "interferent": params.get("interferent"),
                "aps": params.get("aps", {}).get("percent"), "created": params.get("created"),
                "versions": len(tables), "run_id": params.get("run_id"),
                "stages": {k: (v.get("status") if isinstance(v, dict) else None) for k, v in (params.get("stages") or {}).items()}}
        item["fulltexts"] = fulltext_counts(run_dir)
        if not tables:
            stage = {k: str(v or "").lower() for k, v in item["stages"].items()}
            if stage.get("extraction", "").startswith(("skipped", "not applicable")) and stage.get("report", "").startswith("completed"):
                return dict(item, status="no_evidence", rows=0, note="The literature was searched; no eligible article was found, so there is no table.")
            return dict(item, status="no_table", note="No extraction table in this run yet.")
        # a table can be in the folder before the extraction is over (the session writes it while
        # it still waits for full texts): the run's own record says whether that phase is finished
        if str(item["stages"].get("extraction") or "").lower().startswith(("pending", "in progress", "running")):
            item["unfinished"] = True
        # the table is done but the session stopped before it wrote the run's report (a usage limit,
        # for example): the run is still listed under Unfinished runs so that it can be continued
        elif str(item["stages"].get("report") or "").lower().startswith(("pending", "in progress", "running")):
            item["report_pending"] = True
        src = tables[-1]
        item["table"] = os.path.basename(src)
        try:
            text, n = IA.read_table(src, hdr)
        except IA.NoRows:                            # the header only: the search was done and there is nothing to extract
            if item.get("unfinished"):
                return dict(item, status="no_table", note="The extraction table has no rows yet.")
            return dict(item, status="no_evidence", rows=0, note="The literature was searched; no article gave a row for the table.")
        except IA.Stop as e:
            return dict(item, status="invalid", note=str(e).splitlines()[0])
        item["rows"] = n
        dest_name = re.sub(r"_extraction_table_v\d+\.csv$", "_extraction_table.csv", os.path.basename(src))
        scope = params.get("scope", {})
        texts = [params.get("analyte"), item["topic"].split("__")[0], dest_name.split("_")[0], (scope.get("analyte_original") or "").split("(")[0]]
        hits = IA.find_analyte(R, texts)
        folder = hits[0] if len(hits) == 1 else None
        item["analyte_folder"] = folder
        dest = os.path.join(ROOT, folder, "database", dest_name) if folder else None
        # rows of this run that were left out on purpose (no evidence, or rejected by the screening)
        skipped = collections.Counter(left_out.get(f"{folder}/database/{dest_name}", {})) if folder else collections.Counter()
        src_rows = [tuple(r) for r in read_csv_text(text)[1:] if any((v or "").strip() for v in r)]
        wanted = []
        for r in reversed(src_rows):                 # of identical rows, the later ones are the ones left out
            if skipped[r] > 0:
                skipped[r] -= 1
            else:
                wanted.append(r)
        wanted.reverse()
        if len(wanted) != len(src_rows):
            item["left_out"] = len(src_rows) - len(wanted)
        if dest and os.path.exists(dest):
            have = [tuple(r) for r in read_csv_text(open(dest, encoding="utf-8-sig", newline="").read())[1:] if any((v or "").strip() for v in r)]
            item.update(status="imported" if have == wanted else "update", local_rows=len(have))
        elif src_rows and not wanted:
            item.update(status="rejected", note="Every row of this run was left out by the inclusion criteria.")
        else:
            item["status"] = "new"
        # does the database have evidence for this analyte and cause already? Then a run can add what is new
        cause = (R.TABLE_MAP[folder].get(dest_name) or IA.slug(params.get("interferent") or scope.get("interferent_original") or "")) if folder else None
        item["cause_in_database"] = bool(cause) and cause in R.TABLE_MAP[folder].values() if folder else False
        note = taken.get(os.path.realpath(run_dir))
        if note and item["status"] in ("new", "update") and (not note.get("added") or (dest and os.path.exists(dest))) and note.get("print") == hashlib.sha256(open(src, "rb").read()).hexdigest():
            if note.get("rejected"):
                item.update(status="rejected", note=note["rejected"])
                return item
            item.update(status="imported", note=(f"{note['added']} new row{'s' if note['added'] != 1 else ''} added" if note.get("added") else "nothing new for the database")
                        + (f", {note['left_out']} left out (article already in the database)" if note.get("left_out") else ""))
        return item


def run_proposal(path):
    """What the importer would do with a run, and what it still needs to be told."""
    hdr = header()
    run_dir, src, params = IA.resolve_source(path)
    text, n = IA.read_table(src, hdr)
    R = IA.load_registry()
    dest_name = re.sub(r"_extraction_table_v\d+\.csv$", "_extraction_table.csv", os.path.basename(src))
    scope = params.get("scope", {})
    topic = params.get("folder", {}).get("topic", "").split("__")[0]
    hits = IA.find_analyte(R, [params.get("analyte"), topic, dest_name.split("_")[0], (scope.get("analyte_original") or "").split("(")[0]])
    folder = hits[0] if len(hits) == 1 else None
    label = params.get("interferent") or scope.get("interferent_original") or ""
    key = IA.slug(label)
    registered = bool(folder) and dest_name in R.TABLE_MAP[folder]
    causes = {f: [{"key": k, "name": v[0], "concept": v[1]} for k, v in sorted(c.items())] for f, c in R.CANON.items()}
    suggestion = None
    if folder:
        if registered:
            suggestion = R.TABLE_MAP[folder][dest_name]
        elif key in R.CANON[folder]:
            suggestion = key
    concepts = sorted({c for a in R.CANON.values() for _, c in a.values()})
    return {
        "problems": [dict(p, choices=cell_choices(p["column"])) for p in IA.cell_problems(text, hdr)],
        "path": path, "table": os.path.basename(src), "rows": n, "dest_name": dest_name,
        "analyte_label": params.get("analyte") or topic, "interferent_label": label,
        "aps": params.get("aps", {}).get("percent"),
        "analyte_folder": folder, "registered": registered,
        "analytes": [{"folder": f, "component": a["component"], "system": a["system"], "aps": a["aps_percent"]} for f, a in R.ANALYTES.items()],
        "causes": causes, "interferent_key": suggestion, "new_key": key,
        "new_name": english_name(label or scope.get("interferent_original") or ""),
        "deleted": deleted_before(R, folder, dest_name) if folder and not registered else "",
        "concepts": concepts, "concept_guess": (difflib.get_close_matches(key, concepts, n=1, cutoff=0.88) or [None])[0],
        "tables_by_cause": {f: {k: [t for t, kk in m.items() if kk == k and t != dest_name] for k in set(m.values())} for f, m in R.TABLE_MAP.items()},
    }


def english_name(label):
    """The name with a capital first letter; names like "pH" or "HbS" keep their own capitals."""
    first = label.split(" ")[0]
    return label[:1].upper() + label[1:] if first == first.lower() else label


def deleted_before(R, folder, dest_name):
    """The date on which this table was deleted from the database, "" if it never was in it."""
    entries = rowids_load().get(f"{R.ANALYTES[folder]['prefix']}.{dest_name[:-4]}.", [])
    if not entries or any(e["status"] == "active" for e in entries):
        return ""
    return max(e["retired"] or "" for e in entries)


def rowids_load():
    import rowids
    return rowids.load(os.path.join(ROOT, "meta", "row_ids.csv"))


def cell_choices(column):
    """The values a cell of this column may have (none: any number)."""
    if column in TR.DIRECTION_COLUMNS:
        return [*TR.DIRECTIONS, NOT_REPORTED]
    if column == TR.APPRAISAL_COLUMN:
        return [a.capitalize() for a in TR.APPRAISALS] + [NOT_REPORTED]
    return []


def importer_args(p):
    args = [p["path"]]
    for flag, k in (("--analyte-folder", "analyte_folder"), ("--interferent-key", "interferent_key"),
                    ("--interferent-name", "interferent_name"), ("--concept", "concept"), ("--prefix", "prefix"),
                    ("--component", "component"), ("--system", "system"), ("--kind-of-property", "kind_of_property"),
                    ("--unit", "unit"), ("--aps", "aps")):
        v = p.get(k)
        if v not in (None, ""):
            args += [flag, str(v)]
    if "prefix" in p:                                  # a new analyte: synonyms may be empty
        args += ["--synonyms", str(p.get("synonyms") or "").strip()]
    if p.get("allow_duplicate"):
        args.append("--allow-duplicate-cause")
    if p.get("add_only"):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        path = os.path.join(CONFIG_DIR, "leave_out.json")
        json.dump(sorted(int(i) for i in p.get("leave_out") or []), open(path, "w", encoding="utf-8"))
        args += ["--add-only", "--leave-out-json", path]
    if p.get("rejects"):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        path = os.path.join(CONFIG_DIR, "rejects.json")
        json.dump(p["rejects"], open(path, "w", encoding="utf-8"))
        args += ["--reject-json", path]
    if p.get("corrections"):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        path = os.path.join(CONFIG_DIR, "corrections.json")
        json.dump(p["corrections"], open(path, "w", encoding="utf-8"))
        args += ["--correct-json", path]
    return args


def hand_changes(rel):
    """What was done by hand to a table since its rows were last imported as a whole: (rows that
    were changed or added, rows that were removed or changed), as multisets of cell tuples."""
    added, removed, before = collections.Counter(), collections.Counter(), collections.Counter()
    log_ = git("log", "--reverse", "--format=%H%x1f%s", "--", rel, check=False).strip().splitlines()
    for k, line in enumerate(log_):
        sha, subject = line.split("\x1f", 1)
        text = git("show", f"{sha}:{rel}", check=False)
        rows = collections.Counter(tuple(r) for r in read_csv_text(text.lstrip("\ufeff"))[1:] if any((v or "").strip() for v in r))
        if k == 0 or subject.startswith("Update evidence:") or not before:
            added, removed = collections.Counter(), collections.Counter()
        elif not subject.startswith("Add evidence:"):
            new, gone = rows - before, before - rows
            added, removed = (added - gone) + (new - removed), (removed - new) + (gone - added)
        before = rows
    return added, removed


def hand_work_lost(body):
    """Importing a table again puts the run's rows in place of the ones in the database. What the
    user corrected or removed there since would be undone: say which rows, before it happens."""
    hdr = header()
    _, src, _ = IA.resolve_source(body["path"])
    text = IA.corrected_text(IA.read_table(src, hdr)[0], hdr, body.get("corrections"))
    dest = re.sub(r"_extraction_table_v\d+\.csv$", "_extraction_table.csv", os.path.basename(src))
    rel = f"{body.get('analyte_folder')}/database/{dest}"
    if not body.get("analyte_folder") or not os.path.exists(os.path.join(ROOT, rel)):
        return [], []
    drop = {int(r["row"]) for r in body.get("rejects") or []}
    coming = collections.Counter(tuple(r) for i, r in enumerate([r for r in read_csv_text(text) if r][1:], 1) if i not in drop and any((v or "").strip() for v in r))
    added, removed = hand_changes(rel)
    lost, back = list((added - coming).elements()), list((removed & coming).elements())
    # a corrected row and the version of it the run still has: shown together, cell by cell
    pairs = []
    for r in lost:
        same = lambda o: sum(a == b for a, b in zip(r, o))
        o = max(back, key=same, default=None)
        if o and same(o) >= len(hdr) * 0.6:
            back.remove(o)
        else:
            o = None
        pairs.append((r, o))
    at = {c: hdr.index(c) for c in ("Interferent", "Platform/Brand/Method", "Citation")}
    name = lambda r: "   " + " \u00b7 ".join(clip(r[at[c]], 60) for c in at)
    lines, warnings = [], []
    if lost:
        lines += ["", f"Corrected or added by hand, and not in this version of the run ({len(lost)}):"] + [l for r, o in pairs[:30] for l in [name(r)] + [f"      {c}: \"{clip(r[i], 70)}\" would become \"{clip(o[i], 70)}\"" for i, c in enumerate(hdr) if o and r[i] != o[i]]] + ([f"   ... and {len(lost) - 30} more"] if len(lost) > 30 else [])
        warnings.append(f"{len(lost)} row{'s' if len(lost) != 1 else ''} you corrected or added in this table would be overwritten by the run's own version. "
                        "To keep your work, cancel and use \"Add new rows\" instead.")
    if back:
        lines += ["", f"Taken out of the table earlier, and in this version of the run again ({len(back)}):"] + [name(r) for r in back[:30]] + ([f"   ... and {len(back) - 30} more"] if len(back) > 30 else [])
        warnings.append(f"{len(back)} row{'s' if len(back) != 1 else ''} that {'were' if len(back) != 1 else 'was'} taken out of this table (deleted or rejected) would come back.")
    return lines, warnings


def rejected_before(rel, hdr):
    """{row values: [the earlier decisions]} for the rows of this table that were rejected."""
    out = collections.defaultdict(list)
    path = os.path.join(ROOT, "meta", "rejected_rows.csv")
    if os.path.exists(path):
        for r in csv.DictReader(open(path, encoding="utf-8", newline="")):
            if r.get("source_file") == rel:
                out[tuple((r.get(c) or "") for c in hdr)].append({k: r.get(k) or "" for k in ("criteria", "reason", "decided", "date")})
    return out


# ----------------------------------------------------------------------------- screening
def aps_number(v):
    """An APS as it was typed ("2.5", "2,5", "2.5 %"), or None when the field is empty."""
    if v is None or not str(v).strip():
        return None
    try:
        out = IA.decimal(v)
    except ValueError:
        raise Problem(f"The APS \"{str(v)[:30]}\" is not a number. Write it in percent, for example 2.5.")
    if not 0 < out <= 1000:
        raise Problem("The APS must be greater than 0 and at most 1000 percent.")
    return out


def screening(body):
    """Screen an archive run (before import) or a table of the database against the rejection criteria."""
    R = IA.load_registry()
    hdr = header()
    if body.get("kind") == "run":
        _, src, _ = IA.resolve_source(body["path"])
        text, _ = IA.read_table(src, hdr)
        text = IA.corrected_text(text, hdr, body.get("corrections"))
        rows = list(csv.DictReader(io.StringIO(text, newline="")))
        folder = body.get("analyte_folder") or ""
        dest_name = re.sub(r"_extraction_table_v\d+\.csv$", "_extraction_table.csv", os.path.basename(src))
        if folder in R.ANALYTES:
            info = dict(R.ANALYTES[folder], folder=folder)
        else:
            info = {"folder": folder or "new_analyte", "component": body.get("component"), "prefix": body.get("prefix"),
                    "system": body.get("system"),
                    "synonyms": body.get("synonyms"), "aps_percent": aps_number(body.get("aps"))}
        # when rows are only added, the table that is there stays: compare with it as well
        exclude, label = None if body.get("leave_out") is not None else dest_name, os.path.basename(src)
        # the concept of the cause the run is filed under (it decides how criterion 22 treats the specimen)
        key = body.get("interferent_key")
        concept = (IA.concept_id(body["concept"], {c for a in R.CANON.values() for _, c in a.values()}) if body.get("concept") else None) or (R.CANON.get(folder, {}).get(key, (None, None))[1] if key else None)
    else:
        folder, file = body["analyte"], body["file"]
        raw, _ = read_table_file(table_path(folder, file))
        rows = [dict(zip(raw[0], r)) for r in raw[1:]]
        info = dict(R.ANALYTES[folder], folder=folder)
        exclude, label = file, file
        concept = R.CANON[folder][R.TABLE_MAP[folder][file]][1]
    earlier = rejected_before(f"{folder}/database/{dest_name}", hdr) if body.get("kind") == "run" else {}
    doi_status = retracted = None
    if body.get("check_dois"):                       # one switch for both online questions; only the DOIs are sent
        dois = [d for d in (SC.row_doi(r) for r in rows) if d]
        doi_status = SC.check_dois(dois, os.path.join(CONFIG_DIR, "doi_cache.json"))
        retracted = SC.check_retractions(dois, os.path.join(CONFIG_DIR, "retraction_cache.json"))
    # rows that are not taken anyway are not judged; the others keep their numbers in the run's table
    leave = {int(i) for i in body.get("leave_out") or []}
    numbers = [i for i in range(1, len(rows) + 1) if i not in leave]
    rows = [rows[i - 1] for i in numbers]
    result = SC.screen(rows, info, ROOT, exclude_file=exclude, doi_status=doi_status, concept=concept, retracted=retracted)
    for res, r in zip(result, rows):                 # a decision made earlier on the same row is offered again
        told = earlier.get(tuple((r.get(c) or "") for c in hdr))
        if told:
            res["earlier"] = told.pop(0) if len(told) > 1 else told[0]
    if leave:
        for res in result:
            res["row"] = numbers[res["row"] - 1]
            for e in res["reject"]:
                e["detail"] = re.sub(r"(Identical to row )(\d+)( of this table)", lambda m: m.group(1) + str(numbers[int(m.group(2)) - 1]) + m.group(3), e["detail"])
    for res, r in zip(result, rows):
        pct = SC.number(r.get("Percentage change (calculated)"))
        res["preview"] = {"interferent": clip(r.get("Interferent"), 70), "platform": clip(r.get("Platform/Brand/Method"), 60),
                          "change": pct if pct is not None else SC.number(r.get("Percentage change (as reported)")),
                          "citation": clip(r.get("Citation"), 90)}
    unchecked = sum(1 for v in (doi_status or {}).values() if v is None)
    return {"label": label, "aps": info.get("aps_percent"), "aps_note": info.get("aps_note", ""),
            "summary": SC.summary(result), "rows": [r for r in result if r["reject"] or r["check"] or r.get("earlier")],
            "criteria": {k: {"no": v["no"], "title": v["title"], "auto": v["auto"], "hand": v.get("hand", not v["auto"])} for k, v in SC.CRITERIA.items()},
            "dois_checked": doi_status is not None, "dois_unreachable": unchecked,
            "retractions_unknown": sum(1 for v in (retracted or {}).values() if v is None)}


def new_rows(body):
    """The articles of an archive run against those the database has for this analyte and cause."""
    R = IA.load_registry()
    folder, key = body.get("analyte_folder"), body.get("interferent_key")
    if folder not in R.ANALYTES:
        raise Problem("This analyte is not in the database yet: import the whole run.")
    _, src, _ = IA.resolve_source(body["path"])
    hdr = header()
    text = IA.corrected_text(IA.read_table(src, hdr)[0], hdr, body.get("corrections"))
    dest_name = re.sub(r"_extraction_table_v\d+\.csv$", "_extraction_table.csv", os.path.basename(src))
    rows = list(csv.DictReader(io.StringIO(text, newline="")))
    return dict(NR.compare(rows, ROOT, folder, key, R.TABLE_MAP[folder], dest_name, left_out_rows(hdr).get(f"{folder}/database/{dest_name}"),
                           table_history(f"{folder}/database/{dest_name}")),
                label=os.path.basename(src), registered=dest_name in R.TABLE_MAP[folder])


def table_history(rel):
    """Every row a table of the database has held in any commit (rows that were taken out later included)."""
    out, seen = [], set()
    for commit in git("log", "--format=%H", "--", rel, check=False).split():
        text = git("show", f"{commit}:{rel}", check=False)
        for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline="")):
            t = tuple(r.values())
            if t not in seen:
                seen.add(t)
                out.append(r)
    return out


def taken_load():
    try:
        t = json.load(open(TAKEN, encoding="utf-8"))
    except (OSError, ValueError):
        t = {}
    return t if isinstance(t, dict) else {}


def taken_save(path, added, left_out, rejected=""):
    """Note that what this version of the run's table had to give is in the database, or, with
    `rejected` (the reason), that the screening left none of its rows. A newer version of the table is a
    new question."""
    t = taken_load()
    t[os.path.realpath(path)] = {"print": source_print(path)[1], "added": added, "left_out": left_out, "rejected": rejected,
                                 "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
    os.makedirs(CONFIG_DIR, exist_ok=True)
    json.dump(t, open(TAKEN + ".tmp", "w", encoding="utf-8"), indent=1)
    os.replace(TAKEN + ".tmp", TAKEN)


def taken_forget(path):
    t = taken_load()
    if t.pop(os.path.realpath(path), None) is not None:
        json.dump(t, open(TAKEN + ".tmp", "w", encoding="utf-8"), indent=1)
        os.replace(TAKEN + ".tmp", TAKEN)


SCREEN_ALL_LOCK = threading.Lock()
_screen_all = {}


def screening_all():
    """Screen every table of the database; one summary line per table that has something to show.
    Asked twice at the same time, it is worked out once; the answer is kept while no table,
    registry or rule changed."""
    with SCREEN_ALL_LOCK:
        files = glob.glob(os.path.join(ROOT, "*", "database", "*.csv")) + [IA.REGISTRY, os.path.join(ROOT, "meta", "identifier_corrections.csv"), os.path.join(ROOT, "meta", "references_enriched.csv")]
        stamp = tuple(sorted((f, os.stat(f).st_mtime_ns, os.stat(f).st_size) for f in files if os.path.exists(f)))
        if _screen_all.get("stamp") != stamp:
            answer = _screen_everything()
            _screen_all.update(stamp=stamp, answer=dict(answer, at=datetime.datetime.now().astimezone().isoformat(timespec="seconds")))
        return _screen_all["answer"]


def _screen_everything():
    R = IA.load_registry()
    out = []
    for folder in R.ANALYTES:
        info = dict(R.ANALYTES[folder], folder=folder)
        for file in sorted(R.TABLE_MAP[folder]):
            raw, _ = read_table_file(os.path.join(ROOT, folder, "database", file))
            rows = [dict(zip(raw[0], r)) for r in raw[1:]]
            sm = SC.summary(SC.screen(rows, info, ROOT, exclude_file=file, concept=R.CANON[folder][R.TABLE_MAP[folder][file]][1]))
            if sm["rejected"] or sm["to_check"]:
                out.append(dict(sm, analyte=folder, component=info["component"], file=file))
    out.sort(key=lambda t: (-t["rejected"], -t["to_check"]))
    return {"tables": out, "criteria": {k: {"no": v["no"], "title": v["title"], "auto": v["auto"], "hand": v.get("hand", not v["auto"])} for k, v in SC.CRITERIA.items()}}


RETRACTION = {"running": False, "done": 0, "total": 0}
RETRACTION_RESULT = os.path.join(CONFIG_DIR, "retraction_check.json")


def retraction_view():
    try:
        last = json.load(open(RETRACTION_RESULT, encoding="utf-8"))
    except (OSError, ValueError):
        last = None
    return dict(RETRACTION, last=last)


def database_dois():
    """{doi (lower case): [where its rows are]} for the whole database."""
    out = {}
    for folder, tables in IA.load_registry().TABLE_MAP.items():
        for file in sorted(tables):
            with open(os.path.join(ROOT, folder, "database", file), encoding="utf-8-sig", newline="") as fh:
                for i, r in enumerate(csv.DictReader(fh), 1):
                    doi = SC.row_doi(r)
                    if doi:
                        d = out.setdefault(doi.lower(), {"citation": clip(r.get("Citation"), 160), "rows": 0, "tables": {}})
                        d["rows"] += 1
                        d["tables"].setdefault(f"{folder}|{file}", i)
    return out


def start_retraction_check():
    """Ask Crossref about every article of the database, in the background."""
    if RETRACTION["running"]:
        return
    RETRACTION.update(running=True, done=0, total=0, error=None)

    def work():
        try:
            dois = database_dois()
            answer = SC.check_retractions(dois, os.path.join(CONFIG_DIR, "retraction_cache.json"), tell=lambda d, t: RETRACTION.update(done=d, total=t))
            found = [dict(dois[d], doi=d, tables=[{"analyte": k.split("|")[0], "file": k.split("|")[1], "row": n} for k, n in dois[d]["tables"].items()])
                     for d, x in answer.items() if x]
            write_json(RETRACTION_RESULT, {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "articles": len(answer), "found": found,
                                           "unknown": sum(x is None for x in answer.values())})
        except Exception as e:
            RETRACTION["error"] = f"{type(e).__name__}: {e}"
            note_error("the retraction check", e)
        finally:
            RETRACTION["running"] = False

    threading.Thread(target=work, daemon=True).start()


CONTENT_CHECKS = {       # scripts/check_content.py explains them; the order is the order of the list
    "sign_vs_direction": "The sign of the change contradicts the direction", "calculated_vs_reported": "Calculated and reported change do not agree",
    "verdict_vs_number": "The written APS verdict contradicts the number", "citation_vs_reference": "The cited author is not in the full reference",
    "doi_two_pmids": "One DOI, two PMIDs", "pmid_two_dois": "One PMID, two DOIs", "reference_two_dois": "One reference, two DOIs",
    "doi_broken_by_space": "A DOI is broken by a space", "doi_unbalanced": "A DOI has unbalanced brackets", "comparator_as_interferent": "A control arm is written as an interferent",
    "secondary_source": "The value was taken over from another publication", "modelled_value": "The value is a simulation or a calculation",
    "same_result_one_table": "The same result twice in one table", "same_result_two_tables": "The same result in two tables"}


def content_report(check=None):
    """build/content_report.csv, written by every build: things a person should look at."""
    path = os.path.join(ROOT, "build", "content_report.csv")
    if not os.path.exists(path):
        raise Problem("There is no content report yet; it is written by the build (any change you save here makes one).")
    counts, rows = collections.Counter(), []
    for r in csv.DictReader(open(path, encoding="utf-8", newline="")):
        counts[r["check"]] += 1
        if r["check"] == check:
            t = r["table"] if "/" in r["table"] else ""
            rows.append({"row_id": r["row_id"], "analyte": t.split("/")[0], "file": os.path.basename(r["table"]), "row": int(r["row"]) - 1, "detail": clip(r["detail"], 300)})
    order = list(CONTENT_CHECKS)
    return {"at": datetime.datetime.fromtimestamp(os.path.getmtime(path)).astimezone().isoformat(timespec="seconds"), "check": check, "rows": rows,
            "checks": [{"check": k, "title": CONTENT_CHECKS.get(k, k.replace("_", " ")), "n": n} for k, n in sorted(counts.items(), key=lambda x: order.index(x[0]) if x[0] in order else 99)]}


def find_row(row_id):
    """Where a row id is now: {"analyte", "file", "row"}."""
    row_id = str(row_id or "").strip()
    R = IA.load_registry()
    for folder, a in R.ANALYTES.items():
        if not row_id.startswith(a["prefix"] + "."):
            continue
        for file in R.TABLE_MAP[folder]:
            if row_id.startswith(f"{a['prefix']}.{os.path.splitext(file)[0]}."):
                ids = table_row_ids(a["prefix"], file, read_table_file(os.path.join(ROOT, folder, "database", file))[0])
                if row_id in ids:
                    return {"analyte": folder, "file": file, "row": ids.index(row_id) + 1}
    raise Problem(f"The row \"{row_id[:120]}\" is not in the database on this Mac.")


def aps_text(a):
    """The default APS of a registry record as text: "1.5 %" or "0.03 pH"."""
    kind, value, unit = PX.default_aps(a)
    return f"{value:g} {unit}" if kind == "absolute" else f"{value:g} %"


def analyte_block(folder, a):
    q = IA.pystr
    absolute = ""
    if PX.default_aps(a)[0] == "absolute":            # written only when the default APS is an absolute value
        absolute = f'    aps_absolute={float(a["aps_absolute"])!r}, aps_absolute_unit={q(a["aps_absolute_unit"])},\n'
    return (f' {q(folder)}: dict(\n    prefix={q(a["prefix"])}, component={q(a["component"])}, system={q(a["system"])},\n'
            f'    kind_of_property={q(a["kind_of_property"])}, unit={q(a["unit"])},\n'
            f'    aps_percent={float(a["aps_percent"])!r}, aps_note={q(a.get("aps_note", ""))},\n' + absolute
            + (f'    molar_mass={float(a["molar_mass"])!r},\n' if isinstance(a.get("molar_mass"), (int, float)) else "")
            + f'    synonyms={q(a.get("synonyms", ""))}),\n')


def _section(text, name):
    d = re.compile(rf"^{name}\s*=\s*\{{\s*$", re.M).search(text)
    end = re.compile(r"^\}\s*$", re.M).search(text, d.end())
    return d.end(), end.start()


def _cut(text, name, pattern, replacement=""):
    a, b = _section(text, name)
    m = re.compile(pattern, re.M | re.S).search(text, a, b)
    if not m:
        raise Problem(f"could not find the {name} entry in scripts/registry.py; edit it by hand")
    return text[:m.start()] + replacement + text[m.end():]


def registry_edit_analyte(folder, changes):
    R = IA.load_registry()
    new = dict(R.ANALYTES[folder])
    new.update(changes)
    text = open(IA.REGISTRY, encoding="utf-8").read()
    text = _cut(text, "ANALYTES", rf'^[ \t]*"{re.escape(folder)}":[ \t]*dict\(.*?\),[ \t]*\n', analyte_block(folder, new))
    expected = {f: dict(v) for f, v in R.ANALYTES.items()}
    expected[folder] = {k: new.get(k, "") for k in ("prefix", "component", "system", "kind_of_property", "unit", "aps_percent", "aps_note", "synonyms")}
    expected[folder]["aps_percent"] = float(expected[folder]["aps_percent"])
    if PX.default_aps(new)[0] == "absolute":
        expected[folder].update(aps_absolute=float(new["aps_absolute"]), aps_absolute_unit=str(new["aps_absolute_unit"]))
    if isinstance(new.get("molar_mass"), (int, float)):
        expected[folder]["molar_mass"] = float(new["molar_mass"])
    return text, expected, R


def registry_without_analyte(folder):
    R = IA.load_registry()
    text = open(IA.REGISTRY, encoding="utf-8").read()
    f = re.escape(folder)
    text = _cut(text, "ANALYTES", rf'^[ \t]*"{f}":[ \t]*dict\(.*?\),[ \t]*\n')
    for name in ("CANON", "TABLE_MAP"):
        text = _cut(text, name, rf'^[ \t]*"{f}":[ \t]*\{{[ \t]*\n.*?^\s{{0,2}}\}},[ \t]*\n')
    if folder in R.OVERRIDES:
        a, b = _section(text, "OVERRIDES")
        m = re.compile(rf'^[ \t]*"{f}":[ \t]*\{{\}},[ \t]*\n', re.M).search(text, a, b)
        if m:
            text = text[:m.start()] + text[m.end():]
        else:
            text = _cut(text, "OVERRIDES", rf'^[ \t]*"{f}":[ \t]*\{{[ \t]*\n.*?^\s{{0,2}}\}},[ \t]*\n')
    return text, R


def registry_rename_cause(folder, key, name, concept):
    R = IA.load_registry()
    text = open(IA.REGISTRY, encoding="utf-8").read()
    a, b = _section(text, "CANON")
    h = re.compile(rf'^"{re.escape(folder)}":\s*\{{\s*$', re.M).search(text, a, b)
    e = re.compile(r"^\s{0,2}\},\s*$", re.M).search(text, h.end())
    m = re.compile(rf'^[ \t]*"{re.escape(key)}":[ \t]*\(.*\),[ \t]*\n', re.M).search(text, h.end(), e.start())
    if not m:
        raise Problem(f"could not find cause \"{key}\" in scripts/registry.py; edit it by hand")
    text = text[:m.start()] + f" {IA.pystr(key)}: ({IA.pystr(name)}, {IA.pystr(concept)}),\n" + text[m.end():]
    expected = {f: dict(v) for f, v in R.CANON.items()}
    expected[folder][key] = (name, concept)
    return text, expected, R


# ----------------------------------------------------------------------------- research (literature pipeline)
# The research itself is done by Claude Code with the user's own pipeline skill: literature
# search, full-text download through Firefox, extraction into the archive. The manager only
# starts that session unattended, shows its progress, and can stop it. It never touches the
# database: a finished run appears under "New from archive" and is imported from there.
RESEARCH_DIR = os.path.join(CONFIG_DIR, "research")
RESEARCH_SESSIONS = os.path.join(RESEARCH_DIR, "sessions")    # one record per session that is shown: <id>.json
RESEARCH_WORK = os.path.join(RESEARCH_DIR, "work")            # what one session is given for itself: skills, server list
RESEARCH_LEGACY = os.path.join(RESEARCH_DIR, "current.json")  # the one session of earlier versions; taken over when found
# Research sessions at the same time, at most ("max_sessions" in config.json lowers it). Neither this Mac nor
# the databases set this number, but Firefox, which fetches for one run after the other (a little over two
# minutes on average for the first round of a run, seven at most, on 2026-12-25: with ten, the last one waits
# about 20 of the 30 minutes after which a session gives up), and the 5-hour window of the plan (16 searches
# with their continuations filled 94 % of one that evening).
MAX_SESSIONS = 10
PARALLEL_HELPER = (3, 3, 0)                                   # the first archive tool that several runs can use at once
TAKEN = os.path.join(CONFIG_DIR, "taken.json")                 # runs whose new rows were added: {folder: {print, added, left_out, at}}
RESEARCH_REFETCH = os.path.join(RESEARCH_DIR, "refetch.json")  # runs whose missing full texts are being tried again
RESEARCH_AUTO = os.path.join(RESEARCH_DIR, "auto.json")       # how often the manager continued each run by itself
def fallback_skill():
    """The pipeline skill as a session finds it when it did not get the manager's copy: the
    newest set that is on this Mac, under the name Claude Code lists it."""
    names = SKR.current() or SKR.SETS[-1]
    return SKR.session_name(names[SKR.PIPELINE])


# what the unattended session may use: files, the two search servers, and a list of shell
# commands the skills need. This is a list of tools, not a sandbox: python3 can run any code.
RESEARCH_TOOLS = ["Read", "Glob", "Grep", "Skill", "Agent", "Task", "TodoWrite",   # writing is granted for the archive only, see DV.edit_rule()
                  "mcp__led-pubmed__pubmed_search", "mcp__led-pubmed__pubmed_get_article", "mcp__led-pubmed__pubmed_related",
                  "mcp__led-crossref__crossref_search", "mcp__led-crossref__crossref_get_work"] + [
                  f"Bash({c}:*)" for c in ("python3", "sleep", "ls", "cat", "head", "tail", "grep", "wc", "find", "mkdir",
                                           "cp", "date", "echo", "pdftotext", "pdftoppm", "pdfinfo")]


def claude_binary():
    """Claude Code that ships with the Claude desktop app (the newest version), or `claude` on PATH."""
    override = os.environ.get("MANAGER_CLAUDE")
    if override:
        return override if os.path.exists(override) else None
    found = glob.glob(os.path.expanduser("~/Library/Application Support/Claude/claude-code/*/*/claude.app/Contents/MacOS/claude"))
    def ver(p):
        return tuple(int(x) for x in re.findall(r"\d+", p.split("/claude-code/")[1].split("/")[0]))
    found.sort(key=ver)
    return found[-1] if found else None


def agy_binary():
    """Antigravity CLI (`agy`) binary on this Mac, or None when not installed."""
    return DV.agy_binary()


def agy_auth():
    """Whether Antigravity CLI has a Google OAuth subscription sign-in on this Mac (NEVER API keys)."""
    if os.environ.get("MANAGER_AGY"):
        return {"signed_in": True, "method": "test"}
    gdir = os.path.expanduser("~/.gemini")
    if (os.path.isdir(os.path.join(gdir, "antigravity-cli")) or os.path.isfile(os.path.join(gdir, "oauth_creds.json"))
            or os.path.isfile(os.path.join(gdir, "google_accounts.json"))):
        return {"signed_in": True, "method": "oauth"}
    return {"signed_in": False, "method": None}


def gemini_binary():
    """Gemini CLI binary on this Mac, or None when not installed."""
    return DV.gemini_binary()


def gemini_auth():
    """Whether Gemini CLI is signed in with a Google account on this Mac. An API key, Vertex AI or
    Code Assist billing does not count: the manager starts Gemini CLI without those keys, so that
    a session can never run up an API bill."""
    if os.environ.get("MANAGER_GEMINI"):
        return {"signed_in": True, "method": "test"}
    gdir = os.path.expanduser("~/.gemini")
    try:
        st = json.load(open(os.path.join(gdir, "settings.json"), encoding="utf-8"))
        auth_type = str((st.get("security", {}).get("auth", {}) or {}).get("selectedType") or st.get("selectedAuthType") or "")
    except (OSError, ValueError, AttributeError):
        auth_type = ""
    if re.search(r"api|vertex|gca|cloud", auth_type, re.I):
        return {"signed_in": False, "method": auth_type}         # set up for billed access: not used
    if os.path.isfile(os.path.join(gdir, "oauth_creds.json")) or os.path.isfile(os.path.join(gdir, "google_accounts.json")):
        return {"signed_in": True, "method": "oauth"}
    return {"signed_in": False, "method": None}


def search_servers(run=None):
    """The PubMed and Crossref tools of a session: the manager's own server (search_server.py).
    `run`: the run folder in which the searches are recorded, for a research session.
    The names are the manager's own: Antigravity prefers a server of its global settings to one of
    the same name given to a session, and the usual names may be taken there."""
    server = os.path.join(os.path.dirname(os.path.abspath(__file__)), "search_server.py")
    return {name: dict({"command": sys.executable, "args": [server, k]}, **({"env": {"EFLM_SEARCH_RUN": run}} if run else {}))
            for name, k in (("led-pubmed", "pubmed-search"), ("led-crossref", "crossref-search"))}


MODELS_CACHE = os.path.join(CONFIG_DIR, "models.json")
# The program keeps its strings packed together, so an id can run straight into the next word
# ("claude-sonnet-5-6tier_8_40", "claude-haiku-5-5claude-sonnet-5-5"): an id ends where no further
# digit and no "-<character>" follows (that keeps Bedrock / Vertex ids like "...-20250805-v1:0" out).
MODEL_ID = re.compile(rb"claude-(?:fable|mythos|opus|sonnet|haiku)-\d+(?:-\d{1,2})?(?:-\d{8})?(?!\d|-\w)")
MODEL_SCAN = 2                                              # raise when MODEL_ID changes: the cache is read again
FAMILIES = ["fable", "mythos", "opus", "sonnet", "haiku"]
MODEL_CHECK = {"running": False, "done": 0, "total": 0}


def _model_sort(mid):
    m = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-(\d{8}))?", mid)
    fam, major, minor, date = m.group(1), int(m.group(2)), int(m.group(3) or 0), m.group(4) or ""
    return (-major, -minor, FAMILIES.index(fam), date)


def _model_label(mid):
    m = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-(\d{8}))?", mid)
    fam, major, minor, date = m.group(1), m.group(2), m.group(3), m.group(4)
    label = f"{fam.capitalize()} {major}" + (f".{minor}" if minor else "")
    if date:
        label += f" (snapshot {date[:4]}-{date[4:6]}-{date[6:]})"
    return label


def known_models():
    """Every model the installed Claude Code names, newest first, with what is known about
    whether it works for this account. The list is read from the Claude Code program itself, so
    it follows the Claude desktop app's updates. Nothing here is a fixed list."""
    claude = claude_binary()
    try:
        cache = json.load(open(MODELS_CACHE, encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    if os.environ.get("MANAGER_CLAUDE"):                       # tests: a stand-in, with a short list
        ids = ["claude-test-9-1", "claude-test-9", "claude-bad-1"]
        cache = cache if cache.get("source") == "test" else {"source": "test", "ids": ids, "checked": {}}
    elif claude and (cache.get("source") != claude or cache.get("scan") != MODEL_SCAN):
        found = set()
        with open(claude, "rb") as fh:                         # the program lists the ids it knows
            tail = b""
            while True:
                chunk = fh.read(8 << 20)
                if not chunk:
                    break
                found.update(m.decode() for m in MODEL_ID.findall(tail + chunk))
                tail = chunk[-64:]
        ids = sorted(found, key=_model_sort)
        cache = {"source": claude, "scan": MODEL_SCAN, "ids": ids, "checked": cache.get("checked", {}) if cache.get("ids") == ids else {}}
        os.makedirs(CONFIG_DIR, exist_ok=True)
        json.dump(cache, open(MODELS_CACHE, "w", encoding="utf-8"))
    ids = cache.get("ids", [])
    checked = cache.get("checked", {})
    families = [f for f in FAMILIES if any(i.startswith(f"claude-{f}-") for i in ids)]
    version = ""
    if claude and "/claude-code/" in claude:
        version = claude.split("/claude-code/")[1].split("/")[0]
    gem = gemini_binary()
    ag = agy_binary()
    # tests run with a stand-in for Claude and must not ask the real Antigravity CLI
    gemini_list, agy_listed = DV.gemini_model_list(ag, ask=not (os.environ.get("MANAGER_CLAUDE") and not os.environ.get("MANAGER_AGY")))
    return {
        "aliases": [{"id": f, "label": f"{f.capitalize()}, latest version", **checked.get(f, {})} for f in families],
        "models": [{"id": i, "label": _model_label(i) if re.match(r"claude-(fable|mythos|opus|sonnet|haiku)-", i) else i, **checked.get(i, {})} for i in ids],
        "gemini_models": [{"id": m["id"], "label": m["label"], "runtime": m["runtime"], **checked.get(m["id"], {})} for m in gemini_list],
        "agy_models_listed": agy_listed,
        "gemini_installed": bool(gem),
        "agy_installed": bool(ag),
        "claude_version": version, "checked_at": cache.get("checked_at"),
        "checking": dict(MODEL_CHECK),
    }


def check_models():
    """Ask each model for a one-word answer, to learn which ones this account can use."""
    if MODEL_CHECK["running"]:
        return
    info = known_models()
    todo = [m["id"] for m in info["aliases"] + info["models"]]
    claude = claude_binary()
    MODEL_CHECK.update(running=True, done=0, total=len(todo))
    results = {}
    lock = threading.Lock()

    def probe(mid):
        ok, why = False, ""
        try:
            r = subprocess.run([claude, "-p", "Reply with the single word OK", "--model", mid], cwd=CONFIG_DIR,
                               capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
            out = (r.stdout + r.stderr).strip()
            ok = r.returncode == 0 and "error" not in out.lower()[:200]
            if not ok:
                why = clip(re.sub(r"\s+", " ", out), 160)
                # a usage limit, a dropped connection or an expired sign-in says nothing about the
                # model: only an answer that the model is unknown or not permitted disables it
                if not re.search(r"not_found_error|permission_error|unknown model|invalid model|model[^.]{0,40}(does not exist|not found|not available)|not have access to", out, re.I):
                    ok = None
        except subprocess.TimeoutExpired:
            ok, why = None, "no answer within two minutes"
        except OSError as e:
            ok, why = None, str(e)
        with lock:
            results[mid] = {**({} if ok is None else {"ok": ok}), **({"why": why} if why else {})}
            MODEL_CHECK["done"] += 1

    def work():
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            pending = list(todo)
            threads = []
            while pending or threads:
                threads = [t for t in threads if t.is_alive()]
                while pending and len(threads) < 4:
                    t = threading.Thread(target=probe, args=(pending.pop(0),), daemon=True)
                    t.start()
                    threads.append(t)
                time.sleep(0.3)
            try:
                cache = json.load(open(MODELS_CACHE, encoding="utf-8"))
            except (OSError, ValueError):
                cache = {"source": "test" if os.environ.get("MANAGER_CLAUDE") else claude, "ids": [m["id"] for m in info["models"]]}
            cache["checked"] = results
            cache["checked_at"] = datetime.datetime.now().astimezone().isoformat(timespec="minutes")
            json.dump(cache, open(MODELS_CACHE, "w", encoding="utf-8"))
        finally:
            MODEL_CHECK["running"] = False

    threading.Thread(target=work, daemon=True).start()


def chosen_model(body):
    """The model the user picked for an unattended session ('' = the default); refused when the
    availability check found that it does not answer for this account."""
    model = str(body.get("model") or "").strip()
    if model and not re.fullmatch(r"[A-Za-z0-9._\-]+", model):
        raise Problem("The model name may only hold letters, digits, dots and hyphens.")
    if model:
        known = known_models()
        all_models = known["aliases"] + known["models"] + known.get("gemini_models", [])
        entry = next((m for m in all_models if m["id"] == model), None)
        if DV.provider_of(model) == "gemini" and DV.gemini_runtime(model) == "agy" and known.get("agy_models_listed") and not entry \
                and not re.search(r"-(?:low|medium|high|xhigh)$", model):
            raise Problem(f"Antigravity CLI does not offer the model {model} (any more). Choose one of the Gemini models in the list.")
        if entry and entry.get("ok") is False:
            raise Problem(f"The model {model} did not answer for your account when it was checked"
                          + (f": {entry['why']}" if entry.get("why") else ".") + " Choose another model.")
    return model


def sandbox_on():
    """Unattended sessions are confined unless config.json says "sandbox": false."""
    return load_config().get("sandbox", True) is not False


ARCHIVE_GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "archive_guard.py")


def research_sandbox(archive, mcp, run_dir, scratch):
    """How a research session is confined. It can write into its own run folder and its own
    scratch folder, nowhere else: sessions running side by side cannot touch each other's runs.
    The archive tool is a trusted local program that moves downloads out of ~/Downloads and starts
    the PDF converter, so it runs outside the sandbox - but only through the manager's guard
    (archive_guard.py), which fixes the archive and the run and lets a path argument through only
    when it lies inside that run: called freely, the tool could be made to copy any file of this
    Mac into the archive. Everything else runs inside: python3 with any code, find, cp. The guard
    lies outside every folder the session can write to."""
    return DV.sandbox_settings(
        writable=[run_dir, scratch, "~/Library/Logs/FullTextFetcher"],
        unsandboxed=[guard_command(archive, run_dir) + " *"],
        protected=[os.path.join(archive, "_system"), "~/Library/Application Support/FullTextFetcher"],
        unreadable=[mcp])


def guard_command(archive, run_dir):
    """How a session calls the archive tool: for its own run only."""
    return f'python3 "{ARCHIVE_GUARD}" "{archive}" --run "{os.path.relpath(run_dir, archive)}"'


def research_writable(archive):
    """Where a Gemini research session may write. The archive tool runs inside the same sandbox
    there (a Gemini session cannot let one command out of it), so the archive's queue and index
    and the tool's own log folder are writable as well; the folders of the other runs are closed
    (`only_run` in discovery.py)."""
    return [archive, "~/Library/Logs/FullTextFetcher"]


def research_closed(archive):
    """What a Gemini research session must not change inside those folders: the archive tool's
    code and the search server list the manager wrote for it."""
    return [os.path.join(archive, "_system", "tools"), os.path.join(archive, ".agents")]


def session_confinement(kind, provider="claude"):
    """The sentence of a plan that says what an unattended session can and cannot do. It states
    what is enforced, no more."""
    where = "the folder of its own run in the literature archive" if kind == "research" else "its own folder"
    if provider == "gemini":
        if not sandbox_on():
            return ("The Gemini session works on its own and approves its own actions. The sandbox is switched off in the settings "
                    "(\"sandbox\": false), so nothing confines it: it can read, write and run anything with your user's rights, and "
                    "it reads text that comes from publishers.")
        return ("The Gemini session works on its own and approves its own actions, but it runs inside the macOS sandbox: with its "
                "file tools and its shell commands alike it can write only into " + where + (" (and the archive's queue and index)" if kind == "research" else "") + ", the temporary folder and its own "
                "state folder (~/.gemini/antigravity-cli), and it cannot read the usual places of keys, tokens and browser sign-ins. "
                + ("The archive tool's own code is closed to it. " if kind == "research" else "")
                + "Unlike a Claude session, its commands are not cut off from the network: Antigravity CLI offers no way to do that on "
                "a personal account. Its web tools are switched off, so it is told to reach the literature only through PubMed and "
                "Crossref. The session reads text that comes from publishers; these limits are what bound what such text could make it do.")
    if not sandbox_on():
        return ("The session works on its own with a list of allowed tools: reading files, writing files in "
                + where + ", the PubMed and Crossref tools, "
                "and a list of shell commands (python3, ls, cat, find, cp and similar). The sandbox is switched off in the settings "
                "(\"sandbox\": false), so nothing confines those shell commands: python3 can run any code with your user's rights, "
                "and the session reads text that comes from publishers.")
    return ("The session works on its own and is confined. It can write only into " + where + " and the temporary folder, with the "
            "file tools and with shell commands alike; its shell commands run in a sandbox and have no network access. It can read "
            "files elsewhere on this Mac, except the usual places of keys, tokens and browser sign-ins, and the search servers' settings. Its only way out to the network is the "
            "PubMed and Crossref tools, which receive the search terms it sends. "
            + ("The archive tool itself runs outside the sandbox, because it moves the downloaded files and starts the PDF "
               "converter; the session cannot change that tool. " if kind == "research" else "")
            + "The session reads text that comes from publishers; these limits are what bound what such text could make it do.")


def chosen_effort(body):
    """The effort level the user picked for an unattended session ('' = the default)."""
    effort = str(body.get("effort") or "").strip()
    if effort and effort not in DV.EFFORTS:
        raise Problem("Please choose one of the effort levels in the list.")
    return effort


def research_ready():
    cfg = load_config()
    ar = cfg["archive"]
    tool = os.path.join(ar, "_system", "tools", "literature_archive.py")
    ext = {}
    try:
        ext = json.load(open(os.path.join(ar, "_system", "extension_status.json"), encoding="utf-8"))
    except (OSError, ValueError):
        pass
    minutes = None
    try:
        last = datetime.datetime.fromisoformat(ext["last_poll"])
        minutes = round((datetime.datetime.now(last.tzinfo) - last).total_seconds() / 60, 1)
    except (KeyError, ValueError, TypeError):
        pass
    claude = claude_binary()
    auth = claude_auth()
    gem = gemini_binary()
    gauth = gemini_auth()
    ag = agy_binary()
    aauth = agy_auth()
    return {"claude": claude, "signed_in": auth["signed_in"], "signin": signin_state(),
            "gemini": gem, "gemini_signed_in": gauth["signed_in"],
            "agy": ag, "agy_signed_in": aauth["signed_in"],
            "archive_tool": os.path.exists(tool), "firefox_minutes_ago": minutes,
            "firefox_polling": minutes is not None and minutes <= 3,
            "converter_ready": bool(ext.get("converter", {}).get("ready")),
            "firefox_problem": str((ext.get("problem") or {}).get("text") or "") if isinstance(ext.get("problem"), dict) else str(ext.get("problem") or ""),
            "ok": ((bool(claude) and auth["signed_in"] is not False) or (bool(gem) and gauth["signed_in"]) or (bool(ag) and aauth["signed_in"])) and os.path.exists(tool)}


# ----------------------------------------------------------------------------- signing in to Claude
# The unattended sessions use the Claude sign-in of this Mac. When it has ended, the manager can
# start the sign-in itself: Claude Code opens the sign-in page in the browser and waits there for
# the user. The manager never sees a password, a code or a token; it only asks Claude Code
# afterwards whether it is signed in.
_AUTH = {"at": 0.0, "value": {"signed_in": None, "method": None}}
SIGNIN = {"proc": None, "url": None, "started": 0.0, "lock": threading.Lock()}
SIGNIN_MINUTES = 10                                   # an unfinished sign-in is ended after this


def claude_auth(fresh=False):
    """{"signed_in": True | False | None, "method"}: None when it could not be asked."""
    claude = claude_binary()
    if not claude:
        return {"signed_in": None, "method": None}
    if fresh or time.time() - _AUTH["at"] > 20:
        try:
            r = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
            d = json.loads(r.stdout or "{}")
            value = {"signed_in": bool(d.get("loggedIn")), "method": d.get("authMethod")}
        except (OSError, subprocess.SubprocessError, ValueError):
            value = {"signed_in": None, "method": None}
        _AUTH.update(at=time.time(), value=value)
    return _AUTH["value"]


def signin_state():
    p = SIGNIN["proc"]
    running = p is not None and p.poll() is None
    return {"running": running, "url": SIGNIN["url"] if running else None}


def start_signin():
    """Start Claude Code's own sign-in (the Claude subscription, never API billing)."""
    claude = claude_binary()
    if not claude:
        raise Problem("Claude Code was not found. It comes with the Claude desktop app; open that app once and try again.")
    with SIGNIN["lock"]:
        if signin_state()["running"]:
            return signin_state()
        proc = subprocess.Popen([claude, "auth", "login", "--claudeai"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, start_new_session=True)
        DV.SPAWNED.add(proc.pid)
        SIGNIN.update(proc=proc, url=None, started=time.time())

    def follow():
        # only the address of the sign-in page is kept (it is shown when no browser opened);
        # nothing else of the output is stored
        for line in proc.stdout:
            m = re.search(r"https://claude\.ai/oauth/authorize\S*", line)
            if m:
                SIGNIN["url"] = m.group(0)
        proc.wait()
        _AUTH["at"] = 0.0                             # ask again at the next look

    def limit():
        if proc.poll() is None and not STOPPING.wait(SIGNIN_MINUTES * 60) and proc.poll() is None:
            DV.end_process(proc.pid, DV.proc_started(proc.pid))
            _AUTH["at"] = 0.0

    threading.Thread(target=follow, daemon=True).start()
    threading.Thread(target=limit, daemon=True).start()
    return signin_state()


def require_signin():
    if claude_auth(fresh=True)["signed_in"] is False:
        raise Problem("Claude Code is not signed in, so the session would stop at once. Use Sign in in the checks at the top of "
                      "this section, finish the sign-in in your browser, and try again.")


def research_rules(p):
    """What the research session is told about the analyte it works on: its specimen, when the
    analyte is already in the database, and how to call the pre-check."""
    try:
        R = IA.load_registry()
        folder = SC.find_analyte(R.ANALYTES, str(p.get("analyte") or ""))
    except Exception:
        R, folder = None, None
    specimen, extra = "", ""
    if folder:
        specimen = (f"\n- The analyte is defined in this specimen: \"{R.ANALYTES[folder]['system']}\". A row measured in another matrix or vessel "
                    "is extracted only when that difference is itself the interference studied.")
    else:
        extra = f" --system \"{str(p.get('sample_type')).strip().replace(chr(34), chr(39))}\"" if str(p.get("sample_type") or "").strip() else ""
    aps = re.search(r"\d+(?:[.,]\d+)?", str(p.get("aps") or ""))
    if aps and "%" in str(p.get("aps")):             # the pre-check judges the verdicts against the APS of this run
        extra += f" --aps {aps.group(0).replace(',', '.')}"
    return specimen, extra, folder


def research_prompt(p, archive, skill=None, provider="claude", skills_dir=None, run=None, scratch="/tmp"):
    """`run`: the run this session works on, {"run_id", "folder" (relative to the archive), "path"}."""
    skill = skill or fallback_skill()
    specimen, precheck_extra, known_folder = research_rules(p)
    precheck = os.path.join(SCRIPTS, "screen_table.py")
    analyte = known_folder or str(p.get("analyte") or "").replace('"', "'")     # the database's own name when it has the analyte
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    cli_name = "Antigravity CLI" if provider == "agy" else ("Gemini CLI" if provider == "gemini" else "Claude Code")
    if provider in ("gemini", "agy"):
        sandbox_note = """- The whole session runs in a sandbox: your file tools and your shell commands alike can write
  only inside your run folder and the scratch folder. The archive tool,
  called through the guard as shown above, runs in the same sandbox and works there. Do not open
  web pages or use web tools; the literature is reached only through the PubMed and Crossref
  tools. If something fails with "Operation not permitted", do not look for a way around it (no
  BypassSandbox, no other path): write what failed into the report and go on.
"""
    else:
        sandbox_note = """- Shell commands run in a sandbox: they can write only inside your run folder and the scratch
  folder and have no network. The archive tool, called through the guard, is the one exception, and only when it is called
  alone, exactly in the form shown above (no pipe, no redirect, no cd, no second command on the
  line): then it runs outside the sandbox, which its download and conversion steps need. If a
  command fails with "Operation not permitted", do not look for a way around it: write what
  failed into the report and go on.
"""
    skill_hint = (f"Read the pipeline skill instructions in \"{os.path.join(skills_dir, skill, 'SKILL.md')}\" first and follow them exactly." if (provider in ("gemini", "agy") and skills_dir) else f"/{skill}")
    note = f"""
Environment note from the program that started this session (the EFLM Database Manager): you are
running unattended, directly on the user's Mac in {cli_name}, not in a cloud container.
- The literature archive is {archive}. It is already connected: skip Phase 0 step 1.
- Your run is open already; do not call init-run. Its run_id is {run['run_id']} and its folder is
      {run['path']}
  This is the R of every --run-dir. {"It is your working directory." if provider == "claude" else "Your working directory is the archive."}
- Other sessions may be working on other runs of this archive at this very moment. Work on your
  own run only: do not open, read, copy or change the folders of other runs, and take nothing from
  them into your tables. Write into your run folder and nowhere else in the archive.
- Put every helper script and temporary file into your own scratch folder, {scratch}
  (not into /tmp itself, the topic folder or the archive's top folder: other sessions use those names too).
- Where the skill says device_bash, use the Bash tool. Run the archive tool as one plain command,
  without shell variables, through the manager's guard and never directly:
      {guard_command(archive, run['path'])} <command> ...
  This stands for every "literature_archive.py --archive ... <command> ..." of the skills: same
  commands, same options, but no --archive (the guard sets it). --run-dir takes your run only, and
  the paths you pass (--json-file, --input, --csv, --summary-file) must lie inside your run folder
  or the scratch folder; the guard refuses others, and the init-run and migrate commands.
- Where the skill says to create a file under /mnt/user-data/outputs and commit it with
  device_commit_files, write it directly to the path that next-name returns inside the run folder.
  Where it says device_stage_files, read the files where they are.
- Only these shell commands are available: python3, sleep, ls, cat, head, tail, grep, wc, find,
  mkdir, cp, date, echo, pdftotext, pdftoppm, pdfinfo. There is no web access other than the
  PubMed and Crossref tools.
{sandbox_note}{DV.search_tools_note()}
- The literature search is as broad as the question needs, and finding nothing is a result only of
  a complete search. Do not end it early because the first queries show nothing eligible: run every
  query family of the screening skill (P1 to P7, C1 to C8), read every PubMed query to its end and
  100 records of every Crossref query (always in the order of relevance: for C7 and C8 set only the
  date filter, because sorted by date Crossref returns unrelated works), then follow similar articles and references of every
  shortlisted article, and of those this adds, until nothing new comes. With an empty shortlist,
  follow the articles nearest to the question.
  Every search is recorded as it is made in 01_screening/searches.jsonl, and every record found, once, in
  01_screening/found_records.csv. Do not write to these two files. Build the screening log from
  found_records.csv with a script, so that every record has its line; decide from what you read, and
  read the abstract before you exclude a record whose title names the analyte and the interferent.
  This shows what is still missing:
      {guard_command(archive, run['path'])} search-check
  The guard refuses to close the screening or to queue the downloads while something is missing. Only
  a PubMed query with more than 1,000 records may stay unread, when narrower queries took its place:
  add "search_gaps": [{{"query": "<the query as made>", "why": "<which queries took its place>"}}] to
  stages.screening in the same update-params call, and name it in the report.
  When a database does not answer even after repeated calls, leave the screening pending, say so in
  your final message and end; the manager continues the run later.
- Do not sit waiting for full texts that Firefox is still retrying. Once the first download
  round is over, work with what has arrived: convert, extract, write the report, and end. The
  manager watches the download after you and continues this run by itself when more full texts
  arrive, so nothing is lost by ending; waiting in a session only spends the user's usage.
- Firefox fetches for one run at a time, and other runs may be ahead of yours in the queue. If your
  request still waits in the queue after 30 minutes, end the session with a short message that says
  so, and leave the later phases pending: the manager continues this run when the full texts are there.
- Nobody is watching. Ask no questions. If something required is missing or a step cannot be
  done, write what happened into the run's 05_report summary, say it in your final message, and
  stop. Wait for downloads with sleep-based polling as the skill describes; do not use send_later.
- The current time is {now}.

Inclusion rules of the database this run feeds. They apply to this run in addition to the
skills; where a skill says otherwise, these rules win.
- Human specimens only. Exclude animal studies at screening (give the reason "animal study" in
  the screening log) and extract no row whose specimen is not human. A reagent or an interferent
  of animal origin (rabbit thromboplastin, ovine Fab, bovine albumin) does not make a study an
  animal study.{specimen}
- Exclude at screening what is not analytical interference or pre-analytical error for this
  analyte, and articles that have been retracted.
{SKR.SCOPE_RULE}
  This holds also when the interferent of this run is known only for such an effect. Then search for
  its interference with the measurement or the specimen all the same, and when no article shows
  one, finish the run as one without an eligible article (no extraction table; the report says why).
  Do not extract true changes because the run asks for this interferent.
- One row is one measured result of the interferent. Do not write the comparator or control arm
  of a study as a row of its own with a direction; it belongs in the baseline of the rows it is
  compared with. Do not write the same measurement twice.
- Write a value only where the article itself measured it. Where the article only repeats a
  value from another publication, say so in Notes with the words "secondary citation" and name
  that publication; where a value is a simulation or a calculated example, say so in Notes.
- "Absolute change (calculated)" and "(as reported)" hold one signed number followed by its
  unit, for example "-0.05 pH units" or "+0.52 kPa". A range, a rate ("per degree C") or several
  values go into "Magnitude of change (verbatim from source)", not there.
- "Clinical significance vs user APS" begins with "Significant" when the absolute value of the
  percent change is greater than the APS and with "Not significant" when it is not, and says
  which number was compared. The study's own criterion goes into "Significant-bias threshold"
  and "Direction (study criterion)", never into that verdict. Where no percent change can be
  computed, begin with "Not computable".
- After the extraction table is written, run this pre-check and read its whole output:
    python3 "{precheck}" "<path of the extraction table>" --analyte "{analyte}"{precheck_extra}
  It changes nothing. For every row it lists, go back to the source document: correct the row
  if the source supports a correction, remove it if it breaks a rule above, and otherwise leave
  it. Never change a value to make the list shorter. Rows listed as "already in the database"
  (criteria 8 and 12) are information when this run repeats an earlier one: do not remove them. Run the pre-check again after your
  corrections, and put its final summary, with the rows that remain and why, into the report
  under the heading "Pre-check against the inclusion criteria"."""
    if p.get("continue_run"):
        return (f"{skill_hint}\ncontinue the run {p['continue_run']} from its first unfinished phase\n"
                "Full texts may have arrived since the last session (" + (p.get("_auto") or "check the run's status") + "): convert and read every "
                "PDF that the extraction does not cover yet, add its rows as a new version of the table (next-name, never overwriting), run the "
                f"pre-check again and bring the report up to date.\n{note}")
    scope = "".join(f"\n{k}: {p[k]}" for k in ("sample_type", "date_range", "platforms") if p.get(k))
    if p.get("repeat_of"):
        known = known_articles(p["repeat_of"])
        listed = "\n".join("- " + "; ".join(x for x in (a["doi"] and "DOI " + a["doi"], a["pmid"] and "PMID " + a["pmid"], (a["label"][:110] if not a["doi"] else "")) if x) for a in known)
        note = f"""THIS REPEATS AN EARLIER SEARCH ({p['repeat_of']}), to find what it missed. Your run is a new one with its
own folder; leave the earlier run as it is. Do the whole literature search again, independently of it:
- Use your own wordings, not the queries of the earlier run.
""" + (f"""- The database already has these {len(known)} articles for this analyte and interferent. Mark them "already in
  the database" in the screening; do not put them into the DOI list, do not read them and write no row for
  them. Everything else that is relevant belongs into this run, also articles the earlier run listed but
  could not get.
{listed}
""" if known else "") + "\n" + note
    return (f"{skill_hint}\nuse this skill and prepare table for :\nanalyte: {p['analyte']}\ninterferent: {p['interferent']}\n"
            f"analytical performance specification: {p['aps']}{scope}\n{note}")


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
    os.replace(tmp, path)


SESSIONS_LOCK = threading.RLock()                    # held while sessions are counted and one is started


def session_file(sid):
    if not re.fullmatch(r"[\w-]+", str(sid or "")):
        raise Problem("This session is not known.")
    return os.path.join(RESEARCH_SESSIONS, f"{sid}.json")


def save_session(st):
    write_json(session_file(st["id"]), {k: v for k, v in st.items() if k != "running"})


def research_sessions():
    """Every research session that is shown, newest first; "running" says whether its process lives."""
    with SESSIONS_LOCK:
        if os.path.exists(RESEARCH_LEGACY):          # the session of an earlier version of the manager, running or not
            try:
                save_session(json.load(open(RESEARCH_LEGACY, encoding="utf-8")))
                os.remove(RESEARCH_LEGACY)
            except (OSError, ValueError, KeyError, Problem):
                pass
        out = []
        for f in glob.glob(os.path.join(RESEARCH_SESSIONS, "*.json")):
            try:
                st = json.load(open(f, encoding="utf-8"))
                st["running"] = bool(not st.get("stopped") and DV.proc_alive(st.get("pid"), st.get("pstart", "")))
                out.append(st)
            except (OSError, ValueError, AttributeError):
                continue
    return sorted(out, key=lambda st: (st.get("started") or "", st.get("id") or ""), reverse=True)


def running_sessions():
    return [st for st in research_sessions() if st["running"]]


def research_session(sid):
    st = next((x for x in research_sessions() if x["id"] == sid), None)
    if not st:
        raise Problem("This session is no longer in the list.")
    return st


FORGOTTEN = {}                                      # sessions the user took off the list since the app was opened, for "Undo"


def restore_session(sid):
    if sid not in FORGOTTEN:
        raise Problem("This session can no longer be put back on the list.")
    save_session(FORGOTTEN.pop(sid))


def forget_session(st):
    """Take an ended session off the list. Its log and everything in the archive stay."""
    if st.get("running"):
        raise Problem("This session is still running. Stop it first.")
    for folder in (os.path.join(RESEARCH_WORK, st["id"]), st.get("scratch")):
        if folder and os.path.isdir(folder) and (os.path.dirname(folder) == RESEARCH_WORK or os.path.basename(folder).startswith("eflm-led-")):
            shutil.rmtree(folder, ignore_errors=True)
    try:
        os.remove(session_file(st["id"]))
    except OSError:
        pass


def version_tuple(text):
    m = re.match(r"(\d+)\.(\d+)(?:\.(\d+))?", str(text or ""))
    return tuple(int(x or 0) for x in m.groups()) if m else None


def parallel_limit():
    """(how many research sessions may run at once, why it is only one - or ""). Several runs may
    use the archive at once only with an archive tool and a Firefox helper that lock their files."""
    cfg = load_config()
    try:
        want = max(1, min(MAX_SESSIONS, int(cfg.get("max_sessions", MAX_SESSIONS))))
    except (TypeError, ValueError):
        want = MAX_SESSIONS
    versions = []
    try:
        head = open(os.path.join(cfg["archive"], "_system", "tools", "literature_archive.py"), encoding="utf-8").read(20000)
        versions.append(version_tuple((re.search(r'^VERSION\s*=\s*"([^"]+)"', head, re.M) or [None, ""])[1]))
    except OSError:
        versions.append(None)
    try:
        ext = json.load(open(os.path.join(cfg["archive"], "_system", "extension_status.json"), encoding="utf-8"))
        if ext.get("helper_version"):
            versions.append(version_tuple(ext["helper_version"]))
    except (OSError, ValueError, AttributeError):
        pass
    if want > 1 and any(v is None or v < PARALLEL_HELPER for v in versions):
        return 1, ("Only one session at a time: several at once need Full-Text Fetcher's helper " + ".".join(map(str, PARALLEL_HELPER))
                   + " or newer (run the install.sh of its newest version).")
    return want, ""


def same_name(a, b):
    plain = lambda x: re.sub(r"[^a-z0-9]+", " ", str(x or "").lower()).strip()
    return plain(a) == plain(b)


def queued_twin(p):
    return any(same_name(p.get("analyte"), x["params"].get("analyte")) and same_name(p.get("interferent"), x["params"].get("interferent")) for x in queue_load())


def may_start(p, room=True):
    """Refuse a session whose run or search another session works on, or (room) there is no room for."""
    running = running_sessions()
    for st in running:
        q = st.get("params") or {}
        if p.get("continue_run"):
            if p["continue_run"] in (st.get("run_id") or (session_run(st)[1] or {}).get("run_id"), q.get("continue_run")):
                raise Problem("A session is working on this run right now. Wait for it to finish or stop it first.")
        elif same_name(p.get("analyte"), st.get("analyte") or q.get("analyte")) and same_name(p.get("interferent"), st.get("interferent") or q.get("interferent")):
            raise Problem(f"A session is already searching for {p.get('analyte')} \u00b7 {p.get('interferent')}. Wait for it to finish or stop it first.")
    limit, why = parallel_limit()
    if room and len(running) >= limit:
        raise Problem(("A research session is already running. Wait for it to finish or stop it first. " + why).strip() if limit == 1 else
                      f"{len(running)} research sessions are running, which is the most at once. Wait for one to finish or stop one first.")
    return running


def has_room(run_id):
    try:
        may_start({"continue_run": run_id})
        return True
    except Problem:
        return False


def archive_tool(archive, *args, timeout=20):
    """One command of the archive's own tool; its answer is JSON."""
    tool = os.path.join(archive, "_system", "tools", "literature_archive.py")
    r = subprocess.run([sys.executable, tool, "--archive", archive, *args], capture_output=True, text=True, timeout=timeout)
    return json.loads(r.stdout)


def run_facts(archive, run_dir, d):
    """A run as the manager follows it: its own record `d` and what the archive tool says about it."""
    stages = d.get("stages", {})
    run = {"run_id": d.get("run_id"), "folder": os.path.relpath(run_dir, archive),
           "analyte": d.get("analyte"), "interferent": d.get("interferent"), "aps": (d.get("aps") or {}).get("percent"),
           "stages": {k: (v.get("status") if isinstance(v, dict) else None) for k, v in stages.items()},
           "shortlist": (stages.get("screening") if isinstance(stages.get("screening"), dict) else {}).get("shortlist"),
           "rows": (stages.get("extraction") if isinstance(stages.get("extraction"), dict) else {}).get("rows"),
           "missing": fulltext_counts(run_dir)["missing"]}
    try:
        info = archive_tool(archive, "status", "--run-dir", run["folder"])
        dl = info.get("download") or {}
        pdf_dir = os.path.join(archive, dl.get("pdf_folder") or os.path.join(run["folder"], "02_fulltext", "pdf"))
        run.update(status=info.get("status"), downloaded=dl.get("downloaded"), total=dl.get("total"),
                   no_fulltext=dl.get("no_fulltext"), failed=dl.get("failed"),
                   md_running=info.get("md_running"), downloading=info.get("downloading"), queued=info.get("queued"),
                   poll_minutes=(info.get("extension") or {}).get("minutes_ago"), update_minutes=minutes_since(dl.get("updated")),
                   new_pdfs=pdfs_after(pdf_dir, run_dir), by_hand_minutes=by_hand_minutes(run_dir, pdf_dir))
    except Exception:
        pass
    return run


def by_hand_minutes(run_dir, pdf_dir):
    """Minutes since the last full text the user opened in Firefox ("Waiting for you") arrived, or None."""
    ages = []
    for r in fulltext_rows(run_dir):
        if r.get("source") == "opened by you" and r.get("filename"):
            try:
                st = os.stat(os.path.join(pdf_dir, os.path.basename(r["filename"])))
                ages.append((time.time() - max(st.st_mtime, getattr(st, "st_birthtime", 0))) / 60)
            except OSError:
                pass
    return min(ages) if ages else None


def find_archive_run(run_id):
    """(folder, its own record) of the run with this id, or (None, None)."""
    for f in glob.glob(os.path.join(load_config()["archive"], "*__*", "*", "00_parameters.json")):
        d = IA.read_params(os.path.dirname(f))
        if run_id and d.get("run_id") == run_id:
            return os.path.dirname(f), d
    return None, None


def known_articles(run_id):
    """The articles the database has for the analyte and cause of this run."""
    run_dir, d = find_archive_run(run_id)
    if not run_dir:
        return []
    try:
        p = run_proposal(run_dir)
        folder, key = p["analyte_folder"], p["interferent_key"]
    except (IA.Stop, OSError, ValueError, KeyError):         # no usable table in that run: go by the names
        R = IA.load_registry()
        hits = IA.find_analyte(R, [d.get("analyte"), os.path.basename(os.path.dirname(run_dir)).split("__")[0]])
        folder = hits[0] if len(hits) == 1 else None
        key = IA.slug(d.get("interferent") or "")
    if not folder or not key:
        return []
    return NR.known_articles(ROOT, folder, key, IA.load_registry().TABLE_MAP[folder])


def refetch_load():
    try:
        r = json.load(open(RESEARCH_REFETCH, encoding="utf-8"))
    except (OSError, ValueError):
        r = {}
    return r if isinstance(r, dict) else {}


def refetch_save(records):
    os.makedirs(RESEARCH_DIR, exist_ok=True)
    keep = dict(sorted(records.items(), key=lambda x: x[1].get("at") or "", reverse=True)[:50])
    tmp = RESEARCH_REFETCH + ".tmp"
    json.dump(keep, open(tmp, "w", encoding="utf-8"), indent=1)
    os.replace(tmp, RESEARCH_REFETCH)


def is_fetching(run):
    return bool(run.get("queued") or run.get("downloading") or str(run.get("status") or "").lower().startswith(("retrying", "downloading", "queued")))


def session_run(st):
    """(folder, its own record) of the run a session works on, or (None, None)."""
    archive = load_config()["archive"]
    if st.get("run_id"):
        run_dir = os.path.join(archive, st.get("run_dir") or "")
        try:
            d = IA.read_params(run_dir)
            if d.get("run_id") == st["run_id"]:
                return run_dir, d
        except (OSError, ValueError, AttributeError):
            pass
        return find_archive_run(st["run_id"])
    # a session of an earlier version: it made its run folder itself, so the run is found by its names and time
    p, started, newest = st.get("params") or {}, st.get("started", ""), None
    if p.get("continue_run"):
        return find_archive_run(p["continue_run"])
    for f in glob.glob(os.path.join(archive, "*__*", "*", "00_parameters.json")):
        d = IA.read_params(os.path.dirname(f))
        if (d.get("created") or "") >= started[:16] and (newest is None or (d.get("created") or "") > newest[0]) and all(
                not d.get(k) or not p.get(k) or same_name(d[k], p[k]) for k in ("analyte", "interferent")):
            newest = (d.get("created") or "", os.path.dirname(f), d)
    if newest and not any(x.get("run_id") == newest[2].get("run_id") for x in research_sessions()):
        return newest[1], newest[2]
    return None, None


def session_view(st):
    """One session as the Research section shows it."""
    lines, result = DV.read_stream(st["log"])        # also notes the plan usage the session reports
    run_dir, d = session_run(st)
    run = run_facts(load_config()["archive"], run_dir, d) if run_dir else None
    state = "running" if st["running"] else ("stopped" if st.get("stopped") else ("done" if result and result["ok"] else "failed" if result else "ended"))
    out = {"id": st["id"], "params": st["params"], "model": st.get("model") or "default", "effort": st.get("effort") or "default", "started": st.get("started", ""),
           "analyte": st.get("analyte") or st["params"].get("analyte") or (run or {}).get("analyte"),
           "interferent": st.get("interferent") or st["params"].get("interferent") or (run or {}).get("interferent"),
           "state": state, "lines": lines[-400:], "result": result, "run": run, "completion": DV.pipeline_completion(run, state)}
    record = auto_record(auto_key(st, run))
    if load_config().get("auto_continue", True) is False:
        record = dict(record, off=True)
    try:
        ended = (time.time() - os.path.getmtime(st["log"])) / 60
    except OSError:
        ended = 0
    provider = DV.provider_of(st.get("model"))
    rt = DV.gemini_runtime(st.get("model")) if provider == "gemini" else "claude"
    signed = None if state == "running" else (agy_auth()["signed_in"] if rt == "agy" else (gemini_auth()["signed_in"] if provider == "gemini" else claude_auth()["signed_in"]))
    last_words = (result or {}).get("text") or "\n".join(lines[-3:])
    limit = None if state in ("running", "done") else DV.session_limit(st["log"])
    if state in ("failed", "ended") and not (limit or {}).get("resets"):         # no usage report in the log: what the session said
        at = AC.reset_from_text(last_words, time.time() - ended * 60)
        limit = {"window": "five_hour", "resets": at} if at else limit
    action, text = AC.decide({"state": state, "text": last_words},
                             {"limit": limit, "blocked_until": DV.plan_blocked_until() if state != "running" else None, "run": run, "new_pdfs": (run or {}).get("new_pdfs"), "online": state == "running" or online(provider),
                              "signed_in": signed, "provider": provider, "minutes_since_end": ended}, record)
    out["auto"] = {"action": action, "text": text, "count": int(record.get("count") or 0), "off": bool(record.get("off")), "limit": AC.LIMIT}
    # a session that ended because the plan's window was full is not a failed try of this run
    out["at_limit"] = bool(limit and limit.get("resets") and limit["resets"] > time.time() - ended * 60)
    if run and run.get("run_id"):
        choice_note(run["run_id"], st.get("model"), st.get("effort"))
    out["ended_minutes"] = 0 if state == "running" else round(ended, 1)
    return out


CHOICES = os.path.join(RESEARCH_DIR, "choices.json")
_choices = {}                                       # {run id: {"model", "effort"}}: what a run was last worked on with


def choices():
    if not _choices:
        try:
            _choices.update(json.load(open(CHOICES, encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            pass
    return dict(_choices)


def choice_note(run_id, model, effort):
    new = {"model": model or "", "effort": effort or ""}
    if choices().get(run_id) != new:
        with SESSIONS_LOCK:
            _choices[run_id] = new
            write_json(CHOICES, dict(_choices))


def session_views():
    """All sessions as they are shown, looked at side by side (each asks the archive tool)."""
    sessions = research_sessions()[:30]
    if not sessions:
        return []
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_SESSIONS) as pool:
        return list(pool.map(session_view, sessions))


def research_view():
    """What the Research section shows: readiness, the sessions and their progress."""
    views = session_views()
    limit, why = parallel_limit()
    return {"ready": research_ready(), "sessions": views, "running": sum(v["state"] == "running" for v in views), "limit": limit, "limit_note": why,
            "choices": choices(), "queue": queue_view(), "problems": [dict(v, where=k) for k, v in BACKGROUND.items()],
            "refetch": refetch_load(), "quota": DV.quota(), "gemini_quota": DV.agy_quota(refresh=False)}


def minutes_since(iso):
    try:
        t = datetime.datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    now = datetime.datetime.now(t.tzinfo) if t.tzinfo else datetime.datetime.now()
    return max(0.0, (now - t).total_seconds() / 60)


def pdfs_after(folder, run_dir):
    """Full texts in the run's PDF folder that arrived after the run's last extraction table or
    report was written: no session has read them. (The conversion to text is no measure: the
    archive converts a late arrival by itself.) A file taken from the archive's cache keeps the
    date of its first download, so the time it was put into this folder counts as well."""
    written = [os.path.getmtime(f) for sub in ("04_extraction", "05_report") for f in glob.glob(os.path.join(run_dir, sub, "*")) if os.path.isfile(f)]
    if not written:
        return 0                                     # nothing extracted yet: the stages say what is left to do
    since, n = max(written), 0
    for f in glob.glob(os.path.join(folder, "*.pdf")):
        st = os.stat(f)
        if max(st.st_mtime, getattr(st, "st_birthtime", 0)) > since + 1:
            n += 1
    return n


_online = {"claude": {"at": 0.0, "ok": True}, "gemini": {"at": 0.0, "ok": True}}


def online(provider="claude"):
    """Whether the model service (Claude or Gemini) can be reached (asked at most twice a minute)."""
    key = "gemini" if provider == "gemini" else "claude"
    host = "generativelanguage.googleapis.com" if key == "gemini" else "api.anthropic.com"
    slot = _online[key]
    if time.time() - slot["at"] > 30:
        import socket
        try:
            socket.create_connection((host, 443), timeout=5).close()
            slot["ok"] = True
        except OSError:
            slot["ok"] = False
        slot["at"] = time.time()
    return slot["ok"]


def auto_key(st, run):
    """What the manager's own count belongs to: the run, or - for a session that ended before it
    made its run folder - the search it was asked for."""
    if run and run.get("run_id"):
        return run["run_id"]
    p = (st or {}).get("params") or {}
    if p.get("continue_run"):
        return p["continue_run"]
    return "new:" + "|".join(re.sub(r"\s+", " ", str(p.get(k) or "")).strip().lower() for k in ("analyte", "interferent", "aps"))


def auto_records():
    try:
        r = json.load(open(RESEARCH_AUTO, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(r, dict):
        return {}
    return {r["run_id"]: r} if isinstance(r.get("run_id"), str) else r      # earlier versions kept one record only


def auto_record(key):
    """{"run_id", "count", "off"} for this run."""
    r = auto_records().get(key) if key else None
    return r if isinstance(r, dict) else {"run_id": key, "count": 0, "off": False}


def auto_save(record):
    with SESSIONS_LOCK:
        records = dict(auto_records(), **{record["run_id"]: record})
        write_json(RESEARCH_AUTO, dict(list(records.items())[-200:]))


def auto_reset(key):
    """The user took this run up again: the manager's own count for it starts again."""
    with SESSIONS_LOCK:
        records = auto_records()
        if records.pop(key, None) is not None:
            write_json(RESEARCH_AUTO, records)


AUTO_LOCK = threading.Lock()


def session_ready(model):
    """Whether a session with this model could start now (installed, signed in, tools in place, online)."""
    ready = research_ready()
    provider = DV.provider_of(model)
    rt = DV.gemini_runtime(model) if provider == "gemini" else "claude"
    cli_ok = (ready["agy"] and ready["agy_signed_in"]) if rt == "agy" else ((ready["gemini"] and ready["gemini_signed_in"]) if provider == "gemini" else (ready["claude"] and ready["signed_in"]))
    return bool(cli_ok and ready["archive_tool"])


def continue_now(sid):
    """The user does not want to wait for the manager's own next step: continue the run of this session at once."""
    with AUTO_LOCK:
        st = research_session(sid)
        if st["running"]:
            raise Problem("This session is still running.")
        run = session_view(st).get("run") or {}
        if not run.get("run_id"):
            raise Problem("There is no run to continue.")
        if run.get("md_running"):
            raise Problem("The PDF converter is still working on the new full texts. Try again when it has finished.")
        may_start({"continue_run": run["run_id"]})
        if not session_ready(st.get("model") or ""):
            raise Problem("A session cannot start now: look at the points at the top of this section (sign-in, search servers, archive tool).")
        new = int(run.get("new_pdfs") or 0)
        records = refetch_load()
        if run["run_id"] in records:                     # its repeated download is read by this session
            records[run["run_id"]].update(state="continued", new=new)
            refetch_save(records)
        apply_research({"continue_run": run["run_id"], "model": st.get("model") or "", "effort": st.get("effort") or "",
                        "_auto": f"started by the user; {new} full text{'s' if new != 1 else ''} arrived after the last session"})


def refetch_step():
    """Runs whose missing full texts are being tried again: when the download is over, note what came
    of it, and continue the run if there is something new to read and room for a session."""
    records, started = refetch_load(), []
    for run_id, rec in records.items():
        if rec.get("state") not in ("fetching", "waiting"):
            continue
        run_dir, d = find_archive_run(run_id)
        if not run_dir:
            rec.update(state="gone")
            continue
        run = run_facts(load_config()["archive"], run_dir, d)
        if "status" not in run or is_fetching(run) or run.get("md_running"):
            continue                                 # the archive did not answer, or it is still at work
        new = int(run.get("new_pdfs") or 0)
        rec.update(new=new, missing=run.get("missing"))
        if not new:
            rec.update(state="nothing")
            continue
        rec["state"] = "waiting"                     # the PDFs are there; a session has to read them
        if load_config().get("auto_continue", True) is False:
            rec["state"] = "ready"                   # the user starts it with Continue
            continue
        if started or tried_lately(f"continuing {run_id}") or not has_room(run_id) or not session_ready(rec.get("model") or "") or not online(DV.provider_of(rec.get("model") or "")):
            continue
        rec["state"] = "continued"
        started.append((run_id, rec, new))           # one at each look; the next one 45 seconds later
    refetch_save(records)
    for run_id, rec, new in started:
        where = f"continuing {run_id}"
        try:
            apply_research({"continue_run": run_id, "model": rec.get("model") or "", "effort": rec.get("effort") or "",
                            "_auto": f"{new} full text{'s' if new != 1 else ''} arrived after the missing ones were tried again"})
        except Exception as e:                       # not started: it stays in line and is tried again later
            note_error(where, e)
            RETRY_AT[where] = time.time() + RETRY_AFTER
            records = refetch_load()
            if run_id in records:
                records[run_id]["state"] = "waiting"
                refetch_save(records)
            continue
        BACKGROUND.pop(where, None)
        return "continued"
    return None


RETRY_AT, RETRY_AFTER = {}, 600                     # a session that could not be started is tried again after ten minutes


def tried_lately(where):
    return time.time() < RETRY_AT.get(where, 0)


# ---- the waiting list: searches that start by themselves as soon as there is room
RESEARCH_QUEUE = os.path.join(RESEARCH_DIR, "queue.json")


def queue_load():
    try:
        q = json.load(open(RESEARCH_QUEUE, encoding="utf-8"))
        return [x for x in q if isinstance(x, dict) and isinstance(x.get("params"), dict) and x.get("id")] if isinstance(q, list) else []
    except (OSError, ValueError):
        return []


def queue_add(params):
    with SESSIONS_LOCK:
        write_json(RESEARCH_QUEUE, queue_load() + [{"id": secrets.token_hex(4), "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                                                    "params": {k: v for k, v in params.items() if k not in ("op",)}}])


def queue_remove(qid):
    with SESSIONS_LOCK:
        write_json(RESEARCH_QUEUE, [x for x in queue_load() if x["id"] != qid])


def queue_view():
    out = []
    for x in queue_load():
        p, where = x["params"], f"starting {x['params'].get('analyte')} \u00b7 {x['params'].get('interferent')}"
        out.append({"id": x["id"], "at": x.get("at"), "analyte": p.get("analyte"), "interferent": p.get("interferent"), "aps": p.get("aps"), "model": p.get("model") or "default",
                    "effort": p.get("effort") or "default", "repeat_of": p.get("repeat_of"), "error": (BACKGROUND.get(where) or {}).get("text")})
    return out


def queue_step():
    """Start searches of the waiting list, the oldest first, while there is room. Returns how many."""
    n = 0
    for x in queue_load():
        p = x["params"]
        where = f"starting {p.get('analyte')} \u00b7 {p.get('interferent')}"
        if len(running_sessions()) >= parallel_limit()[0]:
            break
        provider = DV.provider_of(p.get("model") or "")
        until = DV.plan_blocked_until() if provider != "gemini" else None
        if tried_lately(where) or (until and time.time() < until + AC.RESET_MARGIN) or not session_ready(p.get("model") or "") or not online(provider):
            continue
        try:
            apply_research(p)
        except Exception as e:
            note_error(where, e)
            RETRY_AT[where] = time.time() + RETRY_AFTER
            continue
        BACKGROUND.pop(where, None)
        queue_remove(x["id"])
        n += 1
    return n


# ---- what the user should hear of: a run that ended, or that needs them
EVENTS, _seen, NEEDS_YOU = [], {}, set()
STARTED_AT = datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def event(title, text, section, needs=False):
    EVENTS.append({"n": (EVENTS[-1]["n"] if EVENTS else 0) + 1, "title": title, "text": clip(text, 200), "section": section, "needs": needs,
                   "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")})
    del EVENTS[:-100]


def watch_views(views):
    """Compare the sessions with how they were at the last look; a run that is over, or that
    waits for the user, is an event. One the manager goes on with by itself is not."""
    NEEDS_YOU.clear()
    for v in views:
        action = (v.get("auto") or {}).get("action")
        now = "busy" if v["state"] == "running" or action in ("wait", "continue") else "needs_user" if action == "needs_user" else "stopped" if v["state"] == "stopped" else "over"
        before = _seen.get(v["id"], "busy" if (v.get("started") or "") >= STARTED_AT else now)
        _seen[v["id"]] = now
        if now == "needs_user":
            NEEDS_YOU.add(v["id"])
        if now == before:
            continue
        name = f"{v.get('analyte') or ''} \u00b7 {v.get('interferent') or ''}".strip(" \u00b7")
        if now == "needs_user":
            event(f"{name} needs you", (v.get("auto") or {}).get("text") or "", "research", needs=True)
        elif now == "over" and v["state"] == "done":
            event(f"{name}: research finished", "Its table is in \"New from archive\" if evidence was found.", "research")
        elif now == "over":
            event(f"{name}: the session ended", "It ended without a result.", "research", needs=True)


def watch_discovery():
    for r in DV.run_states():
        before, _seen["d:" + r["id"]] = _seen.get("d:" + r["id"]), r["state"]
        if before == "running" and r["state"] in ("done", "failed", "ended"):
            event(f"{r['analyte']}: literature screening {'finished' if r['state'] == 'done' else 'ended early'}",
                  f"{r.get('interferents') or 0} interferents found." if r["state"] == "done" else "It can be continued from where it stopped.", "discovery", needs=r["state"] != "done")


# ---- old session logs are large text: kept, but compressed
def compress_logs(folder=None, older_than_days=3):
    """Compress (gzip) the logs of sessions that are no longer in the list. None is deleted: the
    original goes only after its compressed copy was read back and found identical."""
    folder = folder or RESEARCH_DIR
    used = {os.path.realpath(st.get("log") or "") for st in research_sessions()}
    done = 0
    for f in sorted(glob.glob(os.path.join(folder, "*.jsonl"))):
        if STOPPING.is_set():
            break
        try:
            before = os.stat(f)
            if os.path.realpath(f) in used or time.time() - before.st_mtime < older_than_days * 86400:
                continue
            tmp, size = f"{f}.gz.tmp", 0
            digest, back = hashlib.sha256(), hashlib.sha256()
            with open(f, "rb") as src, gzip.open(tmp, "wb", compresslevel=6) as dst:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    digest.update(chunk)
                    dst.write(chunk)
            with gzip.open(tmp, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    back.update(chunk)
                    size += len(chunk)
            after = os.stat(f)
            if back.digest() != digest.digest() or size != after.st_size or after.st_mtime_ns != before.st_mtime_ns:
                os.remove(tmp)
                continue
            os.utime(tmp, ns=(before.st_atime_ns, before.st_mtime_ns))
            os.chmod(tmp, before.st_mode & 0o777)
            os.replace(tmp, f + ".gz")
            os.remove(f)
            done += 1
        except OSError as e:
            note_error("compressing old session logs", e)
            break
    if done:
        note(f"compressed {done} old session logs")
    return done


def auto_step():
    """One look at the research sessions that ended: continue each run that has something to do
    and room for a session. The manager starts at most AC.LIMIT sessions by itself for one run; a
    session the user stopped, or a run the user switched this off for, is left alone."""
    with AUTO_LOCK:
        answer = "continued" if refetch_load() and refetch_step() == "continued" else None
        ended = [st for st in research_sessions() if not st["running"]]
        fetching = False
        views = []
        for st in research_sessions():
            try:
                views.append(session_view(st))
            except Exception as e:                   # one session that cannot be read does not hold up the others
                note_error(f"looking at the session {st.get('id')}", e)
        watch_views(views)
        by_id = {v["id"]: v for v in views}
        for st in ended:
            view = by_id.get(st["id"])
            if not view:
                continue
            auto, run = view.get("auto") or {}, view.get("run") or {}
            fetching = fetching or (is_fetching(run) and run.get("poll_minutes") is not None and run["poll_minutes"] < 3)
            if auto.get("action") in ("none", "done") and view["ended_minutes"] > 2 * 24 * 60:
                forget_session(st)                   # finished two days ago: the run is in the lists below
                continue
            if st.get("stopped") or auto.get("action") != "continue":
                answer = answer or auto.get("action")
                continue
            if (refetch_load().get(run.get("run_id")) or {}).get("state") in ("fetching", "waiting"):
                answer = answer or "wait"            # refetch_step() continues this run
                continue
            key = auto_key(st, run)
            where = f"continuing {key.removeprefix('new:')}"
            if tried_lately(where) or not has_room(run.get("run_id")) or not session_ready(st.get("model")):
                answer = answer or "wait"
                continue
            try:
                if run.get("run_id"):
                    apply_research({"continue_run": run["run_id"], "model": st.get("model") or "", "effort": st.get("effort") or "", "_auto": auto.get("text") or ""})
                else:                                # it ended before it had a run folder: the same search again
                    apply_research(dict({k: v for k, v in (st.get("params") or {}).items() if k not in ("_auto", "from_discovery")}, _auto=auto.get("text") or ""))
                    forget_session(st)
            except Exception as e:                   # nothing was started, so nothing is counted
                note_error(where, e)
                RETRY_AT[where] = time.time() + RETRY_AFTER
                answer = answer or "wait"
                continue
            BACKGROUND.pop(where, None)
            record = auto_record(key)
            # going on after the plan's window reset is not a try of this run that failed
            record.update(run_id=key, count=int(record.get("count") or 0) + (0 if view.get("at_limit") else 1), last=datetime.datetime.now().astimezone().isoformat(timespec="seconds"), why=auto.get("text"))
            auto_save(record)
            answer = "continued"
        if queue_step():
            answer = "continued"
        if fetching:
            keep_awake(["-t", "90"])                 # Firefox is still fetching for a run without a session
        return answer


def keep_awake(how):
    """Keep this Mac from going to sleep by itself while there is work (a closed lid still sends it to sleep)."""
    if load_config().get("keep_awake", True) is False or os.environ.get("MANAGER_CLAUDE") or not os.path.exists("/usr/bin/caffeinate"):
        return
    try:
        p = subprocess.Popen(["/usr/bin/caffeinate", "-i", *how], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        threading.Thread(target=p.wait, daemon=True).start()
    except OSError:
        pass


def auto_watch():
    tidied = 0.0
    while not STOPPING.is_set():
        for where, step in (("looking after the research sessions", auto_step), ("looking after the literature screening", watch_discovery)):
            try:
                step()
                BACKGROUND.pop(where, None)
            except Exception as e:                   # the watch must never end; the next look may work
                note_error(where, e)
        if time.time() - tidied > 86400:             # once a day
            tidied = time.time()
            threading.Thread(target=compress_logs, daemon=True).start()
        STOPPING.wait(45)


# ----------------------------------------------------------------------------- registry edits
def registry_without_table(analyte, file):
    """New text of registry.py with one table (and causes nothing uses any more) removed."""
    R = IA.load_registry()
    text = open(IA.REGISTRY, encoding="utf-8").read()
    key = R.TABLE_MAP[analyte][file]
    exp_map = {a: dict(m) for a, m in R.TABLE_MAP.items()}
    exp_over = {a: dict(m) for a, m in R.OVERRIDES.items()}
    exp_canon = {a: dict(m) for a, m in R.CANON.items()}
    del exp_map[analyte][file]
    had_override = file in exp_over.get(analyte, {})
    exp_over.get(analyte, {}).pop(file, None)
    used = set(exp_map[analyte].values()) | {k for rules in exp_over.get(analyte, {}).values() for _, k in rules}
    dropped = [k for k in ([key] + [k for _, k in R.OVERRIDES.get(analyte, {}).get(file, [])]) if k not in used and k in exp_canon[analyte]]
    dropped = list(dict.fromkeys(dropped))
    for k in dropped:
        del exp_canon[analyte][k]

    def section(name):
        d = re.compile(rf"^{name}\s*=\s*\{{\s*$", re.M).search(text)
        end = re.compile(r"^\}\s*$", re.M).search(text, d.end())
        return d.end(), end.start()

    def cut(pattern, name):
        nonlocal text
        a, b = section(name)
        m = re.compile(pattern, re.M | re.S).search(text, a, b)
        if not m:
            raise Problem(f"could not find the {name} entry to remove in scripts/registry.py; edit it by hand")
        text = text[:m.start()] + text[m.end():]

    cut(rf'^[ \t]*"{re.escape(file)}":[ \t]*"{re.escape(key)}",[ \t]*\n', "TABLE_MAP")
    if had_override:
        cut(rf'^[ \t]*"{re.escape(file)}":[ \t]*\[.*?\],[ \t]*\n', "OVERRIDES")
    for k in dropped:
        a, b = section("CANON")
        h = re.compile(rf'^"{re.escape(analyte)}":\s*\{{\s*$', re.M).search(text, a, b)
        e = re.compile(r"^\s{0,2}\},\s*$", re.M).search(text, h.end())
        m = re.compile(rf'^[ \t]*"{re.escape(k)}":[ \t]*\(.*\),[ \t]*\n', re.M).search(text, h.end(), e.start())
        if not m:
            raise Problem(f"could not find cause \"{k}\" in scripts/registry.py; edit it by hand")
        text = text[:m.start()] + text[m.end():]
    return text, {"TABLE_MAP": exp_map, "OVERRIDES": exp_over, "CANON": exp_canon}, dropped, R


# ----------------------------------------------------------------------------- plans
PLANS = {}


def new_plan(op, params, title, lines, warnings=(), where=()):
    token = secrets.token_urlsafe(16)
    for t in [t for t, x in PLANS.items() if (x["op"] in SESSION_OPS) == (op in SESSION_OPS)]:
        PLANS.pop(t, None)              # one pending plan at a time (sessions and the repository do not disturb each other)
    PLANS[token] = {"op": op, "params": params, "at": time.time(), "head": git("rev-parse", "HEAD", check=False).strip()}
    return {"token": token, "title": title, "lines": list(lines), "warnings": list(warnings), "where": list(where)}


# operations that work on the archive or on a session, never on the repository
SESSION_OPS = ("research", "research_many", "research_stop", "refetch", "discovery", "discovery_stop", "discovery_delete")

LOCAL_ONLY = ["This Mac: the change is made and saved as a local commit (your local backup).",
              "GitHub and the website: not touched until you choose Publish."]


def research_requirements(body):
    """Whatever has to be in place before a research session can start: (readiness, model, provider, runtime)."""
    ready = research_ready()
    model = chosen_model(body)
    provider = DV.provider_of(model)
    rt = DV.gemini_runtime(model) if provider == "gemini" else "claude"
    if rt == "agy":
        if not ready["agy"]:
            raise Problem("Antigravity CLI (agy) was not found on this Mac. Run manager/setup_antigravity.sh in Terminal and sign in with your Google AI Pro account.")
        if not ready["agy_signed_in"]:
            raise Problem("Antigravity CLI is not signed in. Run 'agy' once in Terminal and sign in with your Google AI Pro account (no API key), then try again.")
    elif provider == "gemini":
        if not ready["gemini"]:
            raise Problem("Gemini CLI was not found on this Mac. Install it (e.g. brew install gemini-cli) and try again.")
        if not ready["gemini_signed_in"]:
            raise Problem("Gemini CLI is not signed in with Google. Run 'gemini' once in Terminal and choose 'Sign in with Google', then try again. API keys are not used, so that no API fee can arise.")
    else:
        if not ready["claude"]:
            raise Problem("Claude Code was not found. It comes with the Claude desktop app; open that app once and try again.")
        require_signin()
    if not ready["archive_tool"]:
        raise Problem("The archive tool (_system/tools/literature_archive.py) was not found in the archive folder. Check the folder in Settings.")
    if not os.environ.get("MANAGER_CLAUDE") and not os.environ.get("MANAGER_GEMINI") and not os.environ.get("MANAGER_AGY") and not SKR.current():
        raise Problem("The three literature skills (pipeline, screening, extraction) were not found on this Mac as one complete set. "
                      "Install them in the Claude desktop app, open a session that uses the pipeline once, and try again.")
    return ready, model, provider, rt


def plan(body):
    op = body.get("op")
    if op not in SESSION_OPS and JOB["status"] == "running":
        raise Problem("Another operation is still running. Wait for it to finish.")
    if op not in SESSION_OPS and busy_elsewhere():
        raise Problem("Another copy of the manager is still finishing an operation on this repository (for example one that was running "
                      "when the app was closed). It ends by itself; try again in a moment. Do not commit or discard anything meanwhile.")
    if op == "recover":
        j = interrupted()
        if not j:
            raise Problem("There is nothing to restore: the repository is at its last commit.")
        lines = [f"Interrupted operation: {j['title']}", f"Started: {j['started'].replace('T', ' ')[:16]}", "",
                 f"It left {len(j['files'])} changed file{'s' if len(j['files']) != 1 else ''} behind:"] + ["  " + f for f in j["files"][:40]]
        if len(j["files"]) > 40:
            lines.append(f"  ... and {len(j['files']) - 40} more")
        lines += ["", "Every one of them is put back to the last saved state (the last local commit); files the operation added are removed.",
                  "The interrupted change is not kept: do it again afterwards."]
        return new_plan(op, {}, "Restore after an interrupted operation", lines,
                        ["If you edited any of these files yourself in the meantime, that edit is lost too."],
                        ["This Mac: the listed files go back to the last local commit.", "GitHub and the website: not touched."])
    if op not in ("publish", *SESSION_OPS) and IA.changed_files():
        if interrupted():
            raise Problem("The last operation was interrupted and left changes behind. Restore the repository first (Overview, \"Restore…\").")
        raise Problem("The repository has uncommitted changes that this app did not make. Commit or discard them first (git status).")

    if op == "import":
        if "aps" in body:
            body = dict(body, aps=aps_number(body["aps"]))
        body.pop("_source", None)
        r = sh([PY, os.path.join(SCRIPTS, "import_archive.py"), *importer_args(body), "--dry-run"], check=False, env=BUILD_ENV)
        text = (r.stdout + r.stderr).strip()
        if r.returncode != 0:
            raise Problem(text.replace("STOPPED: ", "").strip() or "the importer could not plan this run")
        if "Nothing to do" in text:
            raise Problem(text)
        lines = [l.rstrip() for l in text.splitlines() if l.strip() and not set(l.strip()) <= {"="} and "dry-run" not in l and l.strip() != "Import plan"]
        warnings = [l.strip().replace("WARNING: ", "") for l in lines if "WARNING" in l]
        cont = [l.strip() for l in lines if l.startswith("           ")]
        if cont and warnings:
            warnings[-1] += " " + " ".join(cont)
        lines = [l.strip() for l in lines if "WARNING" not in l and not l.startswith("           ")]
        lines.append("Rows without any evidence (all 11 data fields empty) are removed before the import.")
        if body.get("add_only"):
            lines.append("No row that is in the database now is changed or removed.")
        else:
            more_lines, more_warnings = hand_work_lost(body)
            lines += more_lines
            warnings += more_warnings
        body = dict(body, _source=source_print(body["path"]))
        return new_plan(op, body, "Add the new rows of a run" if body.get("add_only") else "Import a run of the archive", lines, warnings, LOCAL_ONLY)

    if op == "change_table":
        analyte, file = body["analyte"], body["file"]
        path = table_path(analyte, file)
        rows, stable = read_table_file(path)
        hdr, data = rows[0], rows[1:]
        prefix = IA.load_registry().ANALYTES[analyte]["prefix"]
        ids = table_row_ids(prefix, file, rows)
        rid = lambda i: (ids[i - 1] if 1 <= i <= len(ids) and ids[i - 1] else f"row {i}")
        edits, deletes, adds = body.get("edits") or [], sorted(set(body.get("deletes") or [])), body.get("adds") or []
        if not (edits or deletes or adds):
            raise Problem("There is nothing to change.")
        lines, warnings = [f"Table: {analyte}/database/{file} ({len(data)} rows)"], []
        for e in edits:
            i, col = int(e["row"]), e["column"]
            if not (1 <= i <= len(data)) or col not in hdr:
                raise Problem("an edit points to a row or column that does not exist; reload the table")
            if i in deletes:
                continue
            old = data[i - 1][hdr.index(col)]
            if old == e["value"]:
                continue
            lines.append(f"Change  {rid(i)}  ·  {col}:  \"{clip(old, 90)}\"  →  \"{clip(e['value'], 90)}\"")
        for i in deletes:
            if not (1 <= i <= len(data)):
                raise Problem("a row to delete does not exist; reload the table")
            lines.append(f"Delete  {rid(i)}  ·  {clip(data[i - 1][hdr.index('Interferent')], 60)}  ·  {clip(data[i - 1][hdr.index('Citation')], 60)}")
        for a in adds:
            if not any((a.get(c) or "").strip() for c in hdr):
                raise Problem("a new row is completely empty")
            lines.append(f"Add a row at the end  ·  {clip(a.get('Interferent'), 60)}  ·  {clip(a.get('Citation'), 60)}")
        if len(lines) == 1:
            raise Problem("There is nothing to change: every edited value equals the current value.")
        if len(deletes) >= len(data) and not adds:
            raise Problem("This would delete every row. Use \"Delete table\" instead.")
        if deletes:
            warnings.append("The ids of the deleted rows are retired and never used again; their permalinks stop working after "
                            "publishing. The other rows keep their ids, the corrected ones included. Deleted rows cannot be restored "
                            "from the app once published (they remain in the git history).")
        if not stable:
            warnings.append("This file is stored with unusual quoting; saving rewrites it in the standard CSV form. No other value changes.")
        return new_plan(op, body, "Change evidence rows", lines, warnings, LOCAL_ONLY)

    if op == "delete_table":
        analyte, file = body["analyte"], body["file"]
        path = table_path(analyte, file)
        rows, _ = read_table_file(path)
        _, _, dropped, R = registry_without_table(analyte, file)
        if len(R.TABLE_MAP[analyte]) <= 1:
            raise Problem("This is the last table of the analyte. Removing a whole analyte is not supported by the app; it has to be done by hand (see STRUCTURE.md).")
        lines = [f"Delete the table {analyte}/database/{file} with all its {len(rows) - 1} evidence rows.",
                 "Remove the table from scripts/registry.py."]
        for k in dropped:
            lines.append(f"Remove the interference cause \"{R.CANON[analyte][k][0]}\" ({R.ANALYTES[analyte]['prefix']}.{k}): no other table uses it.")
        warnings = ["Every row id and permalink of this table stops working on the website after publishing; the ids are retired and never used again.",
                    "The rows are not archived elsewhere by the app; they remain only in the git history."]
        return new_plan(op, body, "Delete an evidence table", lines, warnings, LOCAL_ONLY)

    if op == "reject_rows":
        analyte, file = body["analyte"], body["file"]
        rows, stable = read_table_file(table_path(analyte, file))
        rejects = body.get("rejects") or []
        if not rejects:
            raise Problem("No row is marked for rejection.")
        if len({int(r["row"]) for r in rejects}) >= len(rows) - 1:
            whole = registry_without_table(analyte, file)        # no row is left: the table goes, its rows are archived
            if len(whole[3].TABLE_MAP[analyte]) <= 1:
                raise Problem("This would reject every row of the last table of the analyte. Removing a whole analyte is not supported by the app; it has to be done by hand (see STRUCTURE.md).")
        else:
            whole = None
        prefix = IA.load_registry().ANALYTES[analyte]["prefix"]
        by = collections.Counter(c for r in rejects for c in r["criteria"].split("; "))
        lines = [f"Table: {analyte}/database/{file} ({len(rows) - 1} rows)",
                 f"Reject {len(rejects)} row{'s' if len(rejects) != 1 else ''} and remove {'them' if len(rejects) != 1 else 'it'} from the table:"]
        lines += [f"   {n:4d}  criterion {c}" for c, n in by.most_common()]
        lines.append("")
        ids = table_row_ids(prefix, file, rows)
        for r in sorted(rejects, key=lambda r: int(r["row"]))[:60]:
            i = int(r["row"])
            if not (1 <= i < len(rows)):
                raise Problem("a row to reject does not exist; screen the table again")
            lines.append(f"{ids[i - 1] or 'row ' + str(i)}  [{r['criteria']}]  {clip(r['reason'], 170)}")
        if len(rejects) > 60:
            lines.append(f"... and {len(rejects) - 60} more")
        lines.append("")
        lines.append("Every rejected row is archived in full, with its reasons, in meta/rejected_rows.csv.")
        if whole:
            lines.append("No row is left, so the table is removed, also from scripts/registry.py.")
            R = whole[3]
            lines += [f"The interference cause \"{R.CANON[analyte][k][0]}\" ({prefix}.{k}) is removed: no other table uses it." for k in whole[2]]
        warnings = ["The ids of the rejected rows are retired and never used again; the other rows keep their ids."]
        if not stable:
            warnings.append("This file is stored with unusual quoting; saving rewrites it in the standard CSV form. No other value changes.")
        return new_plan(op, body, "Reject rows that fail the inclusion criteria", lines, warnings, LOCAL_ONLY)

    if op == "edit_analyte":
        folder = body["analyte"]
        R = IA.load_registry()
        if folder not in R.ANALYTES:
            raise Problem(f"unknown analyte: {folder}")
        old = R.ANALYTES[folder]
        changes = {}
        for k in ("component", "system", "kind_of_property", "unit", "aps_note", "synonyms"):
            if k in body and str(body[k]).strip() != str(old.get(k, "")).strip():
                changes[k] = str(body[k]).strip()
        if "aps_percent" in body:
            try:
                aps = float(str(body["aps_percent"]).replace(",", "."))
            except ValueError:
                raise Problem("The APS must be a number, in percent.")
            if not (0 < aps <= 1000):
                raise Problem("The APS must be greater than 0 and at most 1000 percent.")
            if abs(aps - float(old["aps_percent"])) > 1e-12:
                changes["aps_percent"] = aps
        # the default APS is a percentage, or an absolute value in one of the units the rows are read in
        was_absolute = PX.default_aps(old)[0] == "absolute"
        if body.get("aps_kind") == "absolute":
            try:
                value = float(str(body.get("aps_absolute", "")).replace(",", "."))
            except ValueError:
                raise Problem("The absolute APS must be a number.")
            if not (0 < value < 1e6) or value != value:
                raise Problem("The absolute APS must be greater than 0.")
            # an absolute APS is in the analyte's reporting unit: absolute changes are brought to it
            unit = PX.reporting_unit(dict(old, **changes))
            if not unit:
                raise Problem("No unit is recognised in this analyte's Unit text, so an absolute APS cannot be set. "
                              "Begin the Unit with one of: " + ", ".join(PX.ABS_UNIT_NAMES) + ".")
            if not was_absolute or abs(value - float(old["aps_absolute"])) > 1e-12:
                changes["aps_absolute"] = value
            if not was_absolute or unit != old.get("aps_absolute_unit"):
                changes["aps_absolute_unit"] = unit
                changes.setdefault("aps_absolute", value)
        elif body.get("aps_kind") == "percent" and was_absolute:
            changes["aps_absolute"], changes["aps_absolute_unit"] = None, ""
        for k in ("component", "system", "kind_of_property", "unit"):
            if k in changes and not changes[k]:
                raise Problem(f"{k.replace('_', ' ')} cannot be empty.")
        if not changes:
            raise Problem("Nothing was changed.")
        registry_edit_analyte(folder, changes)          # fails early if the registry entry cannot be found
        body = dict(body, changes=changes)
        n = sum(1 for _ in glob.glob(os.path.join(ROOT, folder, "database", "*.csv")))
        lines = [f"Analyte: {old['component']} ({folder}, id prefix {old['prefix']})"]
        lines += [f"{k.replace('_', ' ')}:  \"{old.get(k, '')}\"  \u2192  \"{v}\"" for k, v in changes.items() if not k.startswith("aps_absolute")]
        new_default = aps_text(dict(old, **changes))
        if new_default != aps_text(old):
            lines.append(f"default APS:  {aps_text(old)}  \u2192  {new_default}")
        lines.append("The folder name and the id prefix stay the same, so no row id changes.")
        warnings = []
        if "aps_absolute" in changes or "aps_absolute_unit" in changes:
            if PX.default_aps(dict(old, **changes))[0] == "absolute":
                unit = dict(old, **changes)["aps_absolute_unit"]
                warnings.append(f"The default APS of this analyte becomes an absolute value, {new_default}. Every row of its {n} tables is then judged "
                                f"by its absolute change in {unit}. Changes reported in another unit of the same kind are converted; a row with "
                                f"no absolute change, or one that cannot be converted, is \"not computable\". "
                                "Readers of the website can still switch to a percentage. The verdict text inside the tables is not rewritten, "
                                "and criterion 17 of the screening (verdict against the percent change) no longer applies to this analyte.")
            else:
                warnings.append(f"The default APS of this analyte goes back to a percentage, {new_default}. Every row is judged by its percent change again.")
        if "aps_percent" in changes and PX.default_aps(dict(old, **changes))[0] == "percent":
            warnings.append(f"The APS changes from {old['aps_percent']} % to {changes['aps_percent']} %. Every numeric verdict of this analyte "
                            f"(all {n} tables) is recomputed against the new APS, on this Mac now and on the website after publishing. "
                            "The verdict text inside the tables was written for the old APS and is not rewritten; the screening may flag "
                            "rows whose recorded verdict no longer matches (criterion 17).")
        if "component" in changes:
            warnings.append("The analyte's name changes everywhere it is shown: website pages, search, README.")
        return new_plan(op, body, "Change an analyte", lines, warnings, LOCAL_ONLY)

    if op == "delete_analyte":
        folder = body["analyte"]
        R = IA.load_registry()
        if folder not in R.ANALYTES:
            raise Problem(f"unknown analyte: {folder}")
        if len(R.ANALYTES) <= 1:
            raise Problem("This is the last analyte; the database cannot be emptied from the app.")
        registry_without_analyte(folder)
        idx = index_rows(open(os.path.join(ROOT, "meta", "file_index.csv"), encoding="utf-8").read())
        mine = {f: n for (a, f), n in idx.items() if a == folder}
        lines = [f"Delete the analyte {R.ANALYTES[folder]['component']} ({folder}) completely:",
                 f"   {len(mine)} evidence tables with {sum(mine.values())} rows",
                 f"   {len(R.CANON[folder])} interference causes",
                 f"   the folder {folder}/ and its entries in scripts/registry.py", "", "Tables:"]
        lines += [f"   {f}  ({n} rows)" for f, n in sorted(mine.items())]
        warnings = ["After publishing, the analyte's page, all its interferent pages and every row permalink disappear from the website.",
                    "The rows are not archived by the app; they remain only in the git history. This is the largest deletion the app can make."]
        return new_plan(op, body, "Delete an analyte", lines, warnings, LOCAL_ONLY)

    if op == "rename_cause":
        folder, key = body["analyte"], body["key"]
        R = IA.load_registry()
        if key not in R.CANON.get(folder, {}):
            raise Problem(f"unknown interference cause: {folder}/{key}")
        old_name, old_concept = R.CANON[folder][key]
        name = str(body.get("name", "")).strip()
        concept = IA.slug(str(body.get("concept", old_concept)))
        if not name or not concept:
            raise Problem("A cause needs a name and a concept.")
        if (name, concept) == (old_name, old_concept):
            raise Problem("Nothing was changed.")
        registry_rename_cause(folder, key, name, concept)
        lines = [f"Interference cause {R.ANALYTES[folder]['prefix']}.{key} of {R.ANALYTES[folder]['component']}"]
        if name != old_name:
            lines.append(f"name:  \"{old_name}\"  \u2192  \"{name}\"")
        if concept != old_concept:
            lines.append(f"concept:  \"{old_concept}\"  \u2192  \"{concept}\"")
        lines.append("The cause's id stays the same, so no row id and no address changes. The verbatim wording in the rows is not touched.")
        warnings = []
        if concept != old_concept:
            known = {c for a in R.CANON.values() for _, c in a.values()}
            warnings.append(f"The cause moves to the concept \"{concept}\" in the website's matrix and concept pages"
                            + ("." if concept in known else ", which is a new concept (it gets its own row in the matrix)."))
        return new_plan(op, body, "Rename an interference cause", lines, warnings, LOCAL_ONLY)

    if op == "research" and body.get("repeat_of"):   # the names, the APS and the scope come from the earlier run
        _, d = find_archive_run(body["repeat_of"])
        if not d or not d.get("analyte") or not d.get("interferent"):
            raise Problem("The earlier search was not found in the archive.")
        scope = d.get("scope") or {}
        given = (d.get("aps") or {}).get("text") or (f"%{d['aps']['percent']:g}" if isinstance((d.get("aps") or {}).get("percent"), (int, float)) else "")
        body = {"op": op, "repeat_of": body["repeat_of"], "model": body.get("model"), "effort": body.get("effort"),
                "analyte": d["analyte"], "interferent": d["interferent"], "aps": given,
                **{k: scope[k] for k in ("sample_type", "date_range", "platforms") if isinstance(scope.get(k), str) and scope[k]}}

    if op == "research":
        others = may_start(body, room=bool(body.get("continue_run")))
        limit = parallel_limit()[0]
        body = dict(body, queue=len(others) >= limit)         # no room now: it starts by itself as soon as there is
        if body["queue"] and queued_twin(body):
            raise Problem("This search is on the waiting list already.")
        ready, model, provider, rt = research_requirements(body)
        effort = chosen_effort(body)
        if body.get("continue_run"):
            lines = [f"Continue the archive run {body['continue_run']} with the pipeline skill, from its first unfinished phase."]
        else:
            for k in ("analyte", "interferent", "aps"):
                if not str(body.get(k) or "").strip():
                    raise Problem(f"Please give the {k if k != 'aps' else 'analytical performance specification'}.")
            lines = [f"Analyte: {body['analyte']}", f"Interferent: {body['interferent']}", f"Analytical performance specification: {body['aps']}"]
            src = body.get("from_discovery")
            if isinstance(src, dict) and src.get("id"):
                try:
                    st = DV.load_session(DV.run_dir(src["id"]))
                    lines.append(f"Taken from the literature screening of {st['analyte']}: \"{src.get('interferent', '')}\" in its interference list.")
                except Problem:
                    body = {k: v for k, v in body.items() if k != "from_discovery"}
            lines += [f"{k.replace('_', ' ').capitalize()}: {body[k]}" for k in ("sample_type", "date_range", "platforms") if body.get(k)]
            if body.get("repeat_of"):
                n = len(known_articles(body["repeat_of"]))
                lines += ["", f"This repeats the search {body['repeat_of']}, as a new run with its own folder; the earlier one stays as it is.",
                          (f"The {n} article{'s' if n != 1 else ''} the database already has for this cause are not extracted again."
                           if n else "The database has no article for this cause yet, so every article is extracted."),
                          "When it is finished, \"Add new rows\" puts only what is new into the database.", ""]
        if rt == "agy":
            lines += [f"Model: {DV.agy_model_slug(model, effort)} (Antigravity CLI)", f"Effort: {DV.EFFORTS[effort] if effort else 'High (default for Antigravity)'}", "",
                      "Antigravity CLI runs your pipeline skill unattended: it searches PubMed and Crossref, screens the records,",
                      "queues the full texts for Firefox (Full-Text Fetcher), waits for the download and the PDF-to-Markdown",
                      "conversion, checks each PDF is the right article, extracts the 29-column table and writes the report.",
                      "This can take from half an hour to several hours. You can close the manager; the session goes on."]
            warnings = ["Uses ONLY your Google AI Pro/Ultra subscription quota via Antigravity CLI (API keys are stripped so no extra API fee can be billed)."]
        elif provider == "gemini":
            lines += [f"Model: {model} (Gemini CLI)", f"Effort: {DV.EFFORTS[effort] if effort else 'the default of your Gemini CLI settings'}", "",
                      "Gemini CLI runs your pipeline skill unattended: it searches PubMed and Crossref, screens the records,",
                      "queues the full texts for Firefox (Full-Text Fetcher), waits for the download and the PDF-to-Markdown",
                      "conversion, checks each PDF is the right article, extracts the 29-column table and writes the report.",
                      "This can take from half an hour to several hours. You can close the manager; the session goes on."]
            warnings = ["Uses only your Google sign-in in Gemini CLI (API keys are left out, so no API fee can arise) and counts against its usage."]
        else:
            lines += [f"Model: {model or 'the default of your Claude Code settings'}", f"Effort: {DV.EFFORTS[effort] if effort else 'the default of your Claude Code settings'}", "",
                      "Claude Code runs your pipeline skill unattended: it searches PubMed and Crossref, screens the records,",
                      "queues the full texts for Firefox (Full-Text Fetcher), waits for the download and the PDF-to-Markdown",
                      "conversion, checks each PDF is the right article, extracts the 29-column table and writes the report.",
                      "This can take from half an hour to several hours. You can close the manager; the session goes on."]
            warnings = ["This uses your own Claude account and counts against its usage, like a session you start by hand."]
        if not ready["firefox_polling"]:
            warnings.append("Firefox is not answering right now. Open Firefox and sign in with your university access before the download "
                            "phase starts; without it the full texts cannot be fetched and the run stops at the download.")
        if not ready["converter_ready"]:
            warnings.append("The PDF to Markdown converter is not ready; the extraction would read the PDFs directly.")
        if others:
            n = len(others)
            warnings.append(f"{n} other research session{'s are' if n > 1 else ' is'} running. Each session works in a folder of its own and cannot write into another run. "
                            "Firefox fetches for one run after the other, so the full texts can take longer, and together the sessions use your plan's usage that much faster.")
        warnings.append(session_confinement("research", provider))
        where = ["The literature archive: the session writes into the folder of its own run. It is told never to overwrite a file; the folders of other runs and the archive's own tools (_system) are "
                 + ("closed to it." if sandbox_on() else "not technically closed, because the sandbox is switched off."),
                 "This Mac's database, GitHub and the website: not touched. A finished run appears under \"New from archive\"."]
        title = "Start a literature search and extraction" if not body.get("continue_run") else "Continue a run"
        if body["queue"]:
            title = "Put a literature search on the waiting list"
            lines = [f"{len(others)} session{'s are' if len(others) != 1 else ' is'} running, which is the most at once. This search starts by itself as soon as one has ended,", "as long as the manager is open.", ""] + lines
        return new_plan(op, body, title, lines, warnings, where)

    if op == "research_many":
        names = list(dict.fromkeys(re.sub(r"\s+", " ", str(x)).strip() for x in body.get("interferents") or [] if str(x).strip()))
        if not names:
            raise Problem("Please choose at least one interferent.")
        for k in ("analyte", "aps"):
            if not str(body.get(k) or "").strip():
                raise Problem(f"Please give the {k if k != 'aps' else 'analytical performance specification'}.")
        if len(names) > 40:
            raise Problem("At most 40 searches can be put on the waiting list at once.")
        ready, model, provider, rt = research_requirements(body)
        effort = chosen_effort(body)
        base = {k: str(body[k]).strip() for k in ("analyte", "aps", "sample_type", "date_range", "platforms") if str(body.get(k) or "").strip()}
        searches, skipped = [], []
        for name in names:
            q = dict(base, interferent=name, model=model, effort=effort)
            if isinstance(body.get("from_discovery"), dict) and body["from_discovery"].get("id"):
                q["from_discovery"] = {"id": body["from_discovery"]["id"], "interferent": name}
            try:
                may_start(q, room=False)
                if queued_twin(q):
                    raise Problem("on the waiting list already")
                searches.append(q)
            except Problem:
                skipped.append(name)
        if not searches:
            raise Problem("All of these searches are running or on the waiting list already.")
        free = max(0, parallel_limit()[0] - len(running_sessions()) - len(queue_load()))
        now = min(free, len(searches))
        lines = [f"Analyte: {base['analyte']}", f"Analytical performance specification: {base['aps']}", f"Model: {model or 'default of your settings'}, effort: {DV.EFFORTS[effort] if effort else 'default of your settings'}", "",
                 f"{len(searches)} searches, each a run of its own:"] + ["   " + q["interferent"] for q in searches]
        lines += ["", f"{now} start{'s' if now == 1 else ''} now" + (f", {len(searches) - now} wait{'s' if len(searches) - now == 1 else ''} until there is room (at most {parallel_limit()[0]} at once) and then start{'s' if len(searches) - now == 1 else ''} by {'itself' if len(searches) - now == 1 else 'themselves'}, as long as the manager is open." if len(searches) > now else ".")]
        warnings = [f"Left out, because a session or the waiting list has them already: {', '.join(skipped)}."] if skipped else []
        warnings.append(f"{len(searches)} searches use {len(searches)} times the usage of one. If your plan's limit is reached, the rest goes on when it has reset.")
        if not ready["firefox_polling"]:
            warnings.append("Firefox is not answering right now. Open Firefox and sign in with your university access; without it the full texts cannot be fetched.")
        warnings.append(session_confinement("research", provider))
        return new_plan(op, {"searches": searches}, "Start several literature searches", lines, warnings,
                        ["The literature archive: each session writes into the folder of its own run.",
                         "This Mac's database, GitHub and the website: not touched. Finished runs appear under \"New from archive\"."])

    if op == "refetch":
        archive = load_config()["archive"]
        run_dir, d = find_archive_run(body.get("run_id"))
        if not run_dir:
            raise Problem("This run was not found in the archive.")
        ready = research_ready()
        if not ready["archive_tool"]:
            raise Problem("The archive tool (_system/tools/literature_archive.py) was not found in the archive folder. Check the folder in Settings.")
        if any((session_run(st)[1] or {}).get("run_id") == d["run_id"] for st in running_sessions()):
            raise Problem("A session is working on this run right now. Wait for it to finish first.")
        run = run_facts(archive, run_dir, d)
        if is_fetching(run):
            raise Problem("The full texts of this run are already in the download queue.")
        missing = [r for r in fulltext_rows(run_dir) if r.get("status") != "downloaded" and (r.get("doi") or r.get("pmid"))]
        if not missing:
            raise Problem("This run has no missing full text that could be tried again.")
        model, effort = chosen_model(body), chosen_effort(body)
        by_itself = load_config().get("auto_continue", True) is not False
        never = sum(r.get("status") == "nofulltext" for r in missing)
        lines = [f"{d.get('analyte')} \u00b7 {d.get('interferent')}  ({d['run_id']})",
                 f"Try {len(missing)} missing full text{'s' if len(missing) != 1 else ''} again ({len(fulltext_rows(run_dir)) - len(missing)} are there already and are not fetched again)", ""]
        lines += [f"   {str(r.get('label') or r.get('doi') or r.get('pmid'))[:110]}" for r in missing[:12]]
        if len(missing) > 12:
            lines.append(f"   ... and {len(missing) - 12} more")
        lines += ["", "Firefox (Full-Text Fetcher) fetches them; the literature is not searched again.",
                  ("If new full texts arrive, the manager continues the run by itself: a session adds their rows as a new version of the table and updates the report."
                   if by_itself else "If new full texts arrive, use Continue: a session then adds their rows as a new version of the table and updates the report."),
                  f"That session: model {model or 'default of your settings'}, effort {DV.EFFORTS[effort] if effort else 'default of your settings'}."]
        warnings = []
        if not ready["firefox_polling"]:
            warnings.append("Firefox is not answering right now. The request waits in the queue until Firefox is open, with your university access.")
        if never:
            warnings.append(f"For {never} of them no source had a full text last time; they may stay missing.")
        warnings.append("Fetching uses none of your plan's usage. Only a session that reads new full texts does.")
        return new_plan(op, {"run_id": d["run_id"], "model": model, "effort": effort}, "Try the missing full texts again", lines, warnings,
                        ["The literature archive: the request goes into its download queue; new PDFs are added to the run's folder. Nothing there is overwritten.",
                         "This Mac's database, GitHub and the website: not touched."])

    if op == "discovery":
        ready = DV.ready(claude_binary(), search_servers(), gemini=gemini_binary(), agy=agy_binary())
        if DV.running():
            raise Problem("A literature screening is already running. Wait for it to finish or stop it first.")
        model = chosen_model(body)
        provider = DV.provider_of(model)
        rt = DV.gemini_runtime(model) if provider == "gemini" else "claude"
        if rt == "agy":
            if not ready["agy"]:
                raise Problem("Antigravity CLI (agy) was not found on this Mac. Run manager/setup_antigravity.sh in Terminal and sign in with your Google AI Pro account.")
            if not agy_auth()["signed_in"]:
                raise Problem("Antigravity CLI is not signed in. Run 'agy' once in Terminal and sign in with your Google AI Pro account (no API key), then try again.")
        elif provider == "gemini":
            if not ready["gemini"]:
                raise Problem("Gemini CLI was not found on this Mac. Install it (e.g. brew install gemini-cli) and try again.")
            if not gemini_auth()["signed_in"]:
                raise Problem("Gemini CLI is not signed in with Google. Run 'gemini' once in Terminal and choose 'Sign in with Google', then try again. API keys are not used, so that no API fee can arise.")
        else:
            if not ready["claude"]:
                raise Problem("Claude Code was not found. It comes with the Claude desktop app; open that app once and try again.")
            require_signin()
        if not ready["skill"]:
            raise Problem(f"The skill {DV.SKILL_NAME} was not found on this Mac. Install it in the Claude desktop app, open a session that uses it once, and try again.")
        effort = chosen_effort(body)
        mode = str(body.get("mode") or "")
        if not body.get("continue") and not str(body.get("analyte") or "").strip():
            raise Problem("Please give the analyte.")
        if mode not in DV.MODES:
            raise Problem("Please choose Fast search or Deep search.")
        model_line = (f"Model: {DV.agy_model_slug(model, effort)} (Antigravity CLI)" if rt == "agy"
                      else (f"Model: {model} (Gemini CLI)" if provider == "gemini" else f"Model: {model or 'the default of your Claude Code settings'}"))
        effort_line = f"Effort: {DV.EFFORTS[effort] if effort else ('High (default for Antigravity)' if rt == 'agy' else ('the default of your Gemini CLI settings' if provider == 'gemini' else 'the default of your Claude Code settings'))}"
        if body.get("continue"):
            st = DV.load_session(DV.run_dir(body["continue"]))
            if st["running"]:
                raise Problem("This search is still running.")
            analyte = st["analyte"]
            title = "Continue a literature screening"
            lines = [f"Analyte: {analyte}", f"Search: {DV.MODES[mode]}" + (f" (it was a {DV.MODES[st['mode']].lower()} so far)" if st["mode"] != mode else ""),
                     model_line, effort_line, "",
                     "The session loads the working files of this search and goes on from where they stop;",
                     "queries that are already in its search log are not repeated."]
        else:
            analyte = re.sub(r"\s+", " ", str(body.get("analyte") or "")).strip()
            if not analyte:
                raise Problem("Please give the analyte.")
            if len(analyte) > 120:
                raise Problem("The analyte name is too long (120 characters at most).")
            body = dict(body, analyte=analyte)
            title = "Start a literature screening"
            lines = [f"Analyte: {analyte}", f"Search: {DV.MODES[mode]}"]
            if str(body.get("notes") or "").strip():
                lines.append(f"Note for the search: {str(body['notes']).strip()}")
            lines += [model_line, effort_line, ""]
        cli_label = "Antigravity CLI" if rt == "agy" else ("Gemini CLI" if provider == "gemini" else "Claude Code")
        lines += [f"{cli_label} runs your interference discovery skill unattended. Given only the analyte, it searches PubMed and",
                  "Crossref for everything reported to interfere with its measurement and writes an inventory in which every",
                  "interference is backed by its sources, each with full citation, PMID and DOI."]
        if mode == "deep":
            lines += ["Deep search: every category of the skill's taxonomy in both databases, then a dedicated search for each",
                      "interferent found, repeated until a round finds nothing new."]
        else:
            lines += ["Fast search: the open sweep and the core categories in both databases, and one confirming round.",
                      "Not every category is searched and saturation is not checked; it can be continued as a deep search later."]
        warnings = ["Uses ONLY your Google AI Pro/Ultra subscription quota via Antigravity CLI (API keys are stripped so no extra API fee can be billed)." if rt == "agy" else ("Uses only your Google sign-in in Gemini CLI (API keys are left out, so no API fee can arise) and counts against its usage." if provider == "gemini" else "This uses your own Claude account and counts against its usage, like a session you start by hand.")]
        if mode == "deep":
            warnings.append("A deep search of a well-studied analyte can take one to two hours or more and a large share of your plan's usage. "
                            "If it stops at the plan's limit, nothing is lost: continue it later from where it stopped.")
        else:
            warnings.append("A fast search usually takes about 15 to 30 minutes.")
        if running_sessions():
            warnings.append("Research sessions (Research section) are running at the same time; all of them draw on the same usage.")
        warnings.append(session_confinement("discovery", provider))
        where = ["The manager's own folder: the working files and the result of this search (" + DV.DIR + ").",
                 "This Mac's database, the literature archive, GitHub and the website: not touched.",
                 "You can close the manager; the session goes on and is shown again when you come back."]
        return new_plan(op, body, title, lines, warnings, where)

    if op == "discovery_stop":
        st = DV.load_session(DV.run_dir(body.get("id")))
        if not st["running"]:
            raise Problem("This search is not running.")
        cli_label = "Gemini CLI" if DV.provider_of(st.get("model")) == "gemini" else "Claude Code"
        return new_plan(op, body, "Stop the running literature screening",
                        [f"Analyte: {st['analyte']}", f"The {cli_label} session is stopped now.",
                         "What it has found so far stays; the search can be continued later from where it stopped."],
                        [], ["The manager's own folder: nothing is deleted.", "Database, archive, GitHub and website: not touched."])

    if op == "discovery_delete":
        d = DV.run_dir(body.get("id"))
        st, info = DV.summary(d)
        if st["running"]:
            raise Problem("Stop the search before deleting it.")
        return new_plan(op, body, "Delete a literature screening",
                        [f"Analyte: {st['analyte']}", f"Search: {info['mode_label']}, started {st['created'].replace('T', ' ')[:16]}",
                         f"Result so far: {info['interferents']} interferents, {info['rows']} evidence rows", "",
                         "The folder of this search, with its working files, table and report, is moved to the Trash."],
                        ["Files you already saved to Downloads are not affected."],
                        ["The manager's own folder: this search is removed (it stays in the Trash until you empty it).",
                         "Database, archive, GitHub and website: not touched."])

    if op == "research_stop":
        st = research_session(body.get("id"))
        if not st["running"]:
            raise Problem("This session is no longer running.")
        cli_label = "Gemini CLI" if DV.provider_of(st.get("model")) == "gemini" else "Claude Code"
        names = " \u00b7 ".join(str(x) for x in (st.get("analyte") or st["params"].get("analyte"), st.get("interferent") or st["params"].get("interferent")) if x) or st["params"].get("continue_run")
        return new_plan(op, {"id": st["id"]}, "Stop a research session",
                        [f"{names}", f"This {cli_label} session is stopped now; other sessions go on.", "Files it has already written stay in the archive; the run can be continued later."],
                        [], ["The literature archive: nothing is deleted.", "Downloads already queued for Firefox go on."])

    if op == "publish":
        if IA.changed_files():
            raise Problem("There are uncommitted changes that this app did not make. Commit or discard them first.")
        branch = git("rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
        if branch != "main":
            raise Problem(f"This repository is on the branch \"{branch}\", not on main. Publishing works from main only.")
        fetch_origin(force=True)
        commits = git("log", "--format=%h  %s", "origin/main..HEAD").strip().splitlines()
        if not commits:
            raise Problem("Everything on this Mac is already on GitHub.")
        if int(git("rev-list", "--count", "HEAD..origin/main").strip() or 0):
            raise Problem("GitHub has changes that are not on this Mac. Use \"Update this Mac\" first.")
        owner, repo = remote()
        stat = git("diff", "--stat", "origin/main", "HEAD", "--", "*/database/*.csv").strip().splitlines()
        lines = [f"Send {len(commits)} local change{'s' if len(commits) != 1 else ''} to GitHub:"] + ["   " + c for c in commits]
        if stat:
            lines += ["Evidence tables affected:"] + ["   " + s.strip() for s in stat[:-1]][:20]
        files = git("diff", "--name-only", "origin/main", "HEAD").split("\n")
        code = [(label, sum(1 for f in files if f.startswith(prefix))) for label, prefix in
                (("the manager program (manager/)", "manager/"), ("the build scripts (scripts/)", "scripts/"),
                 ("the website (site/)", "site/"), ("the GitHub workflows", ".github/"))]
        code = [(label, n) for label, n in code if n]
        warnings = []
        if code:
            lines += ["", "Not only data: this also sends changes to"] + [f"   {label}: {n} file{'s' if n != 1 else ''}" for label, n in code]
            warnings.append("This publish contains program changes as well as data. They go to the public repository together; "
                            "the app cannot send one without the other.")
        lines += ["", "Before anything is sent, the data layer is rebuilt and validated once more (about half a minute)."]
        return new_plan(op, body, "Publish to GitHub and the website", lines, warnings,
                        [f"GitHub (github.com/{owner}/{repo}): updated at once. The repository is public.",
                         "Website: GitHub rebuilds the data and the site and runs the tests; the change is visible a few minutes later.",
                         "This cannot be undone from the app. A published change stays in the public history."])

    if op in ("discard", "pull"):
        on_main()
    if op == "discard":
        commits = git("log", "--format=%h  %s", "origin/main..HEAD").strip().splitlines()
        if not commits:
            raise Problem("There is nothing unpublished to discard.")
        lines = [f"Throw away {len(commits)} unpublished local change{'s' if len(commits) != 1 else ''}:"] + ["   " + c for c in commits]
        files = git("diff", "--name-only", "origin/main", "HEAD").split("\n")
        n_code = sum(1 for f in files if f.startswith(("manager/", "scripts/", "site/", ".github/")))
        warnings = ["Everything in the list is removed from this Mac, and the repository goes back to exactly what is on GitHub."]
        if n_code:
            warnings.append(f"The list is not only data: {n_code} file{'s' if n_code != 1 else ''} of the manager program, the build scripts or the website "
                            "would go back to the GitHub version too.")
        warnings.append("A backup reference is kept on this Mac (refs/manager-backup/...), from which the discarded changes can be brought back with git.")
        return new_plan(op, body, "Discard unpublished changes", lines, warnings,
                        ["This Mac: the listed changes are removed.", "GitHub and the website: not touched."])

    if op == "pull":
        fetch_origin(force=True)
        n = int(git("rev-list", "--count", "HEAD..origin/main").strip() or 0)
        if not n:
            raise Problem("This Mac already has everything that is on GitHub.")
        if git("log", "--format=%h", "origin/main..HEAD").strip():
            raise Problem("This Mac has unpublished changes and GitHub has other changes. This needs to be merged by hand (git).")
        lines = [f"Bring {n} change{'s' if n != 1 else ''} from GitHub to this Mac:"] + ["   " + c for c in git("log", "--format=%h  %s", "HEAD..origin/main").strip().splitlines()]
        return new_plan(op, body, "Update this Mac from GitHub", lines, [], ["This Mac: updated and rebuilt.", "GitHub and the website: not touched."])

    if op == "import_many":
        runs, seen, lines, warnings = [], set(), [], []
        for r in body.get("runs") or []:
            r = {k: r.get(k) for k in ("path", "analyte_folder", "interferent_key", "interferent_name", "concept", "rejects", "new_cause")}
            if not r.pop("new_cause"):               # a cause the registry has: its name and concept stay as they are
                r.pop("concept")
            if (r["analyte_folder"], r["interferent_key"]) in seen:
                raise Problem(f"Two of the chosen runs are about the same cause ({r['interferent_name']}). Import one of them now and the other one afterwards with \"Add new rows\".")
            seen.add((r["analyte_folder"], r["interferent_key"]))
            x = sh([PY, os.path.join(SCRIPTS, "import_archive.py"), *importer_args(r), "--dry-run"], check=False, env=BUILD_ENV)
            if x.returncode != 0:
                raise Problem(f"{r['interferent_name']}: " + (x.stderr or x.stdout).replace("STOPPED: ", "").strip()[-600:])
            field = lambda k: next((l.split(":", 1)[1].strip() for l in x.stdout.splitlines() if l.strip().startswith(k)), "")
            lines += [f"{r['analyte_folder']} \u00b7 {field('interferent ')}", f"   {field('rows ')} rows" + (f", {len(r['rejects'])} left out by the screening" if r.get("rejects") else ""), f"   {field('destination')}"]
            warnings += [f"{r['interferent_name']}: " + l.strip().replace("WARNING: ", "") for l in x.stdout.splitlines() if "WARNING:" in l]
            runs.append(dict(r, _source=source_print(r["path"])))
        if not runs:
            raise Problem("Please choose at least one run.")
        return new_plan(op, {"runs": runs}, f"Import {len(runs)} runs from the archive", lines, warnings,
                        ["This Mac: all of them are written, checked by one build and saved as one local commit. If one fails, none is imported."] + LOCAL_ONLY[1:])

    if op == "undo_last":
        ahead = git("log", "--format=%h  %s", "origin/main..HEAD", check=False).strip().splitlines()
        if not ahead:
            raise Problem("There is no unpublished change to undo. A change that is on GitHub cannot be taken back here.")
        files = git("diff", "--name-only", "HEAD~1", "HEAD", "--", "*/database/*.csv", "scripts/registry.py", "meta/rejected_rows.csv", check=False).split()
        lines = ["This change is taken back:", "   " + ahead[0], "", "Files that go back to how they were before it:"] + ["   " + f for f in files[:20]]
        if len(ahead) > 1:
            lines += ["", f"{len(ahead) - 1} earlier unpublished change{'s stay' if len(ahead) > 2 else ' stays'} as {'they are' if len(ahead) > 2 else 'it is'}."]
        return new_plan(op, {}, "Undo the last change", lines, [], ["This Mac: the change is undone and the data is rebuilt. It is kept and can be brought back.", "GitHub and the website: not touched."])
    if op == "restore_backup":
        b = next((x for x in backups() if x["ref"] == body.get("ref")), None)
        if not b:
            raise Problem("There is nothing to bring back under this name.")
        if not b["fits"]:
            raise Problem("Something else was changed or published since, so these changes cannot simply be put back on top of it. "
                          "They are still kept on this Mac (" + b["ref"] + ").")
        return new_plan(op, {"ref": b["ref"]}, "Bring back undone or discarded changes", [f"Removed on {b['at']}, brought back now:"] + ["   " + c for c in b["commits"][:40]], [],
                        ["This Mac: the changes are there again, as local commits.", "GitHub and the website: not touched until you choose Publish."])

    raise Problem(f"unknown operation: {op}")


# ----------------------------------------------------------------------------- applying
JOB = {"id": None, "status": "idle", "log": [], "result": None, "title": ""}            # the operation on the repository
SESSION_JOB = dict(JOB, log=[])                     # starting, stopping, queueing a session: never waits for the other one
REPO_LOCK = None                                    # held while a job runs (.git/manager.lock)
LOCK = threading.Lock()
SESSION_OP_LOCK = threading.Lock()
_worker = threading.local()                         # which of the two jobs this thread works for


def log(msg=""):
    """A line for the window that shows the operation. Outside an operation (the watch that
    continues runs by itself) there is no such window, and the line goes nowhere."""
    job = getattr(_worker, "job", None)
    if job is not None:
        job["log"] += str(msg).splitlines() or [""]


# present while an operation is changing the repository; one per repository, so two clones do not share it
JOURNAL = os.path.join(CONFIG_DIR, "journal-" + hashlib.sha1(ROOT.encode("utf-8")).hexdigest()[:10] + ".json")


def lock_path():
    """The lock that says a manager is changing this repository. It lives in the git directory,
    wherever that is (a worktree's .git is a file); without one, in the manager's own folder."""
    r = sh(["git", "rev-parse", "--absolute-git-dir"], check=False)
    d = r.stdout.strip() if r.returncode == 0 and os.path.isdir(r.stdout.strip()) else CONFIG_DIR
    return os.path.join(d, "manager.lock")


def busy_elsewhere():
    """True when another manager process holds the repository lock (for example the back end of
    an app that was quit while an operation ran, and is finishing it)."""
    if JOB["status"] == "running":
        return False
    try:
        with open(lock_path(), "a") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(fh, fcntl.LOCK_UN)
    except OSError:
        return False                                 # the lock file cannot be opened: nothing to conclude
    return False
STOPPING = threading.Event()                            # the app asked the back end to quit while a job runs


def journal_write(title):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = JOURNAL + ".tmp"
    json.dump({"title": title, "root": ROOT, "head": git("rev-parse", "HEAD").strip(),
               "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}, open(tmp, "w", encoding="utf-8"))
    os.replace(tmp, JOURNAL)


def journal_clear():
    for p in (JOURNAL, JOURNAL + ".tmp"):
        try:
            os.remove(p)
        except OSError:
            pass


def interrupted(during_job=False):
    """The operation that was cut off (the back end was killed, the Mac lost power) and left
    changes behind, or None. A journal whose operation left nothing behind is simply dropped.
    While a job runs the journal belongs to that job, so nothing is reported (the restore job
    itself asks with during_job)."""
    if JOB["status"] == "running" and not during_job:
        return None
    if not during_job and busy_elsewhere():          # its journal belongs to a job that is still running
        return None
    legacy = os.path.join(CONFIG_DIR, "journal.json")        # written by a version that kept one journal for all repositories
    if not os.path.exists(JOURNAL) and os.path.exists(legacy):
        try:
            if json.load(open(legacy, encoding="utf-8")).get("root") == ROOT:
                os.replace(legacy, JOURNAL)
        except (OSError, ValueError):
            pass
    try:
        j = json.load(open(JOURNAL, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if j.get("root") != ROOT:
        return None
    files = IA.changed_files()
    if not files:
        journal_clear()
        return None
    # the commit of the operation is there: it was cut off after its work was saved, so whatever
    # is changed now was changed later and is not its leftover (Restore would wipe it)
    if j.get("head") and j["head"] != git("rev-parse", "HEAD", check=False).strip():
        journal_clear()
        return None
    return {"title": j.get("title", ""), "started": j.get("started", ""), "files": files}


GENERATED = IA.GENERATED                            # the files the build writes; see scripts/import_archive.py


def restore_to_last_commit(keep=()):
    """Put the tracked files back to the last commit, staged or not, and remove the files that
    were added since. Files named in `keep` are not this operation's: they are left exactly as
    they are. Returns the files that still differ afterwards, `keep` excluded (normally none)."""
    keep = set(keep)
    if not keep:
        git("reset", "-q", "--hard", "HEAD")
    else:                                            # something else changed meanwhile: touch only what is ours
        git("reset", "-q")
        tracked = set(git("ls-files", "-z").split("\0"))
        ours = [f for f in git("diff", "--name-only", "HEAD").splitlines() if f and f not in keep and f in tracked]
        for i in range(0, len(ours), 200):
            git("checkout", "HEAD", "--", *ours[i:i + 200])
    for name in git("ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if not name or name in keep:
            continue
        p = os.path.join(ROOT, name)
        try:
            os.remove(p)
        except OSError:
            continue
        d = os.path.dirname(p)
        try:
            while d != ROOT and os.path.isdir(d) and not os.listdir(d):  # folders the operation created
                os.rmdir(d)
                d = os.path.dirname(d)
        except OSError:
            pass
    return [f for f in IA.changed_files() if f not in keep]


def drop_regenerated():
    """After a rebuild on a clean tree, tracked documents may differ from their committed copy
    (a generator changed since they were committed). Those copies are put back: they are not
    part of any operation, and left as they are they would block every later one. Files that
    are not tracked are never touched. Returns the names that were put back."""
    tracked = set(git("ls-files", "-z").split("\0"))
    stale = [f for f in IA.changed_files() if f in tracked and GENERATED.match(f)]
    if stale:
        git("checkout", "--", *stale)
        log("  put back to the committed copy (the build writes them differently): " + ", ".join(stale[:6]) + (f" and {len(stale) - 6} more" if len(stale) > 6 else ""))
    return stale


def rollback(keep=()):
    """Undo the operation. `keep` names files that changed meanwhile and are not the operation's:
    they are neither undone nor counted against the restore."""
    keep = set(keep)
    log("Restoring every file to the last commit ...")
    if keep:
        log("  left as they are (changed by something else meanwhile): " + ", ".join(sorted(keep)[:6]) + (f" and {len(keep) - 6} more" if len(keep) > 6 else ""))
    try:
        left = restore_to_last_commit(keep)
    except Problem as e:
        log(f"NOT restored: git could not reset the repository ({str(e)[:300]}). Look at it with git status before doing anything else.")
        return False
    if left:
        r = None
    else:
        r = sh([PY, os.path.join(SCRIPTS, "build_all.py")], check=False, env=BUILD_ENV)
        drop_regenerated()                           # the rebuild must not leave the tree dirty again
        left = [f for f in IA.changed_files() if f not in keep]
    if left:
        log("NOT fully restored. These files still differ from the last commit: " + ", ".join(left[:8])
            + (f" and {len(left) - 8} more" if len(left) > 8 else "") + ". Look at them with git status before doing anything else.")
        return False
    if r is None or r.returncode != 0 or "all checks passed" not in r.stdout:
        log("Restored: every file is back at the last commit. The data layer could not be rebuilt afterwards; use Refresh, and if the overview looks wrong run the build by hand.")
        return True
    log("Restored. Nothing was changed." if not keep else "Restored: nothing of this operation is left. The files named above are as they were found.")
    return True


def build_and_check():
    log("Rebuilding the data layer and validating it (about half a minute) ...")
    if os.environ.get("MANAGER_TEST_FAIL_BUILD") == "1":          # used only by manager/tests
        raise Problem("The build did not pass:\n(test) forced failure")
    if os.environ.get("MANAGER_TEST_SLOW_BUILD"):                 # used only by manager/tests
        time.sleep(float(os.environ["MANAGER_TEST_SLOW_BUILD"]))
    r = sh([PY, os.path.join(SCRIPTS, "build_all.py")], check=False, env=BUILD_ENV)
    if r.returncode != 0 or "all checks passed" not in r.stdout:
        raise Problem("The build did not pass:\n" + "\n".join((r.stdout + r.stderr).strip().splitlines()[-20:]))
    for line in r.stdout.splitlines():
        if line.startswith(("WARN", "parquet web layer", "evidence rows", "content check")):
            log("  " + line)
    r = sh([PY, os.path.join(SCRIPTS, "audit_evidence.py"), ROOT], check=False)
    if r.returncode != 0:
        raise Problem("The evidence audit failed:\n" + (r.stdout + r.stderr)[-1500:])
    log("  all checks passed")


def commit(message):
    changed = IA.changed_files()                     # exactly what was checked, nothing that appears meanwhile
    if changed:
        git("add", "-A", "--", *changed)
    bad = [f for f in git("diff", "--cached", "--name-only").splitlines()
           if re.search(r"\.(pdf|xlsx|numbers|sqlite|parquet)$", f, re.I) or f.startswith("build/")]
    if bad:
        git("reset", "-q")
        raise Problem(f"files that must never be committed were staged: {bad}")
    if not git("diff", "--cached", "--name-only").strip():
        raise Problem("the operation changed nothing")
    if os.environ.get("MANAGER_TEST_FAIL_COMMIT") == "1":         # used only by manager/tests
        raise Problem("(test) the commit failed after the files were staged")
    git("commit", "-q", "-m", message)
    log("Saved on this Mac as a local commit: " + git("log", "-1", "--format=%h %s").strip())


def still_clean():
    """The plan was made on a clean repository. If a file changed since (another program, a
    session editing the code), stop before anything is touched: such a change would be committed
    with the operation, or wiped by its rollback."""
    dirty = IA.changed_files()
    if dirty:
        raise Problem("The repository changed since this plan was made (for example " + dirty[0] + "). Nothing was done. "
                      "Commit or discard that change, then review the operation again.")


def foreign_files(mine):
    """Files that differ from the last commit and are neither the operation's own (`mine`) nor
    written by the build: something else changed them while the operation ran."""
    # the build also brings the ledger of row ids up to date (new ids, retired ids): that is the
    # operation's own change, though not a regenerated document
    return IA.foreign_files(set(mine) | {"meta/row_ids.csv"})


def transaction(mutate, message):
    still_clean()
    journal_write(message.splitlines()[0])
    mine = None
    try:
        own = mutate()
        mine = own if isinstance(own, set) else set(IA.changed_files())        # what the operation itself changed
        build_and_check()
        other = foreign_files(mine)                  # the build takes half a minute: did anything else change meanwhile?
        if other:
            raise Problem("A file changed while the data layer was being rebuilt (for example " + other[0] + "). The operation was "
                          "undone and that file was left as it is. Commit or discard it, then do the operation again.")
        commit(message)
    except Exception:
        # never undo, and never commit, what the operation did not make
        keep = foreign_files(mine) if mine is not None else []
        if rollback(keep):
            journal_clear()
        raise
    journal_clear()


def apply_change_table(p):
    analyte, file = p["analyte"], p["file"]
    path = table_path(analyte, file)
    rows, _ = read_table_file(path)
    hdr, data = rows[0], [list(r) for r in rows[1:]]
    edits, deletes, adds = p.get("edits") or [], set(p.get("deletes") or []), p.get("adds") or []
    for e in edits:
        i = int(e["row"])
        if i in deletes:
            continue
        data[i - 1][hdr.index(e["column"])] = e["value"]
    kept = [r for i, r in enumerate(data, 1) if i not in deletes]
    kept += [[(a.get(c) or "") for c in hdr] for a in adds]
    prefix = IA.load_registry().ANALYTES[analyte]["prefix"]
    corrected = {int(e["row"]): data[int(e["row"]) - 1] for e in edits if int(e["row"]) not in deletes}

    def mutate():
        record_in_ledger(prefix, file, rows, deleted=sorted(deletes), corrected=corrected)
        write_table_file(path, [hdr] + kept)
        if read_table_file(path)[0] != [hdr] + kept:      # what is on disk must be exactly the plan
            raise Problem("the rewritten table does not match the plan; nothing was saved")

    n_e = len({(int(e["row"]), e["column"]) for e in edits if int(e["row"]) not in deletes})
    parts = [f"{n_e} value{'s' if n_e != 1 else ''} changed" if n_e else "", f"{len(deletes)} row{'s' if len(deletes) != 1 else ''} deleted" if deletes else "",
             f"{len(adds)} row{'s' if len(adds) != 1 else ''} added" if adds else ""]
    transaction(mutate, f"Edit evidence: {analyte} / {file}\n\n" + ", ".join(x for x in parts if x) + " (through the manager app)")


def remove_table(analyte, file):
    """Take a table out of the registry and remove its file (inside a transaction)."""
    new_text, expected, _, _ = registry_without_table(analyte, file)
    open(IA.REGISTRY, "w", encoding="utf-8").write(new_text)
    N = IA.load_registry()
    if N.TABLE_MAP != expected["TABLE_MAP"] or N.OVERRIDES != expected["OVERRIDES"] or N.CANON != expected["CANON"]:
        raise Problem("the edit of scripts/registry.py did not produce the expected registry")
    os.remove(os.path.join(ROOT, analyte, "database", file))


def apply_delete_table(p):
    analyte, file = p["analyte"], p["file"]
    n = len(read_table_file(table_path(analyte, file))[0]) - 1

    def mutate():
        remove_table(analyte, file)

    transaction(mutate, f"Delete evidence table: {analyte} / {file} ({n} rows)\n\n(through the manager app)")


def apply_reject_rows(p):
    analyte, file = p["analyte"], p["file"]
    path = table_path(analyte, file)
    rows, _ = read_table_file(path)
    hdr = rows[0]
    drop = {int(r["row"]) for r in p["rejects"]}
    if any(not (1 <= i < len(rows)) for i in drop):
        raise Problem("a row to reject does not exist; screen the table again")
    prefix = IA.load_registry().ANALYTES[analyte]["prefix"]
    today = datetime.date.today().isoformat()
    entries = [{"source_file": f"{analyte}/database/{file}", "original_row": int(r["row"]), "criteria": r["criteria"],
                "reason": r["reason"], "decided": r.get("decided", "manual"), "date": today,
                "values": dict(zip(hdr, rows[int(r["row"])]))} for r in p["rejects"]]
    kept = [hdr] + [r for i, r in enumerate(rows[1:], 1) if i not in drop]

    def mutate():
        record_in_ledger(prefix, file, rows, deleted=sorted(drop))
        if len(kept) > 1:
            write_table_file(path, kept)
            if read_table_file(path)[0] != kept:
                raise Problem("the rewritten table does not match the plan; nothing was saved")
        else:
            remove_table(analyte, file)
        SC.archive_rejected(ROOT, hdr, entries)

    by = collections.Counter(c for r in p["rejects"] for c in r["criteria"].split("; "))
    transaction(mutate, f"Reject {len(drop)} rows by the inclusion criteria: {analyte} / {file}\n\n"
                + "\n".join(f"{n} x criterion {c}" for c, n in by.most_common()) + "\n\nArchived in meta/rejected_rows.csv (through the manager app)")


def apply_edit_analyte(p):
    folder = p["analyte"]
    text, expected, R = registry_edit_analyte(folder, p["changes"])

    def mutate():
        open(IA.REGISTRY, "w", encoding="utf-8").write(text)
        N = IA.load_registry()
        if N.ANALYTES != expected or N.CANON != R.CANON or N.TABLE_MAP != R.TABLE_MAP or N.OVERRIDES != R.OVERRIDES:
            raise Problem("the edit of scripts/registry.py did not produce the expected registry")

    parts = [f"{k} -> {v}" for k, v in p["changes"].items() if not k.startswith("aps_absolute")]
    if any(k.startswith("aps_absolute") for k in p["changes"]):
        parts.append(f"default APS -> {aps_text(expected[folder])}")
    transaction(mutate, f"Change analyte {folder}: " + ", ".join(parts) + "\n\n(through the manager app)")


def apply_delete_analyte(p):
    folder = p["analyte"]
    text, R = registry_without_analyte(folder)

    def mutate():
        open(IA.REGISTRY, "w", encoding="utf-8").write(text)
        N = IA.load_registry()
        drop = lambda d: {k: v for k, v in d.items() if k != folder}
        if N.ANALYTES != drop(R.ANALYTES) or N.CANON != drop(R.CANON) or N.TABLE_MAP != drop(R.TABLE_MAP) or N.OVERRIDES != drop(R.OVERRIDES):
            raise Problem("the edit of scripts/registry.py did not produce the expected registry")
        shutil.rmtree(os.path.join(ROOT, folder))

    transaction(mutate, f"Delete analyte: {folder}\n\n(through the manager app)")


def apply_rename_cause(p):
    folder, key = p["analyte"], p["key"]
    R0 = IA.load_registry()
    name = str(p.get("name", "")).strip()
    concept = IA.slug(str(p.get("concept", R0.CANON[folder][key][1])))
    text, expected, R = registry_rename_cause(folder, key, name, concept)

    def mutate():
        open(IA.REGISTRY, "w", encoding="utf-8").write(text)
        N = IA.load_registry()
        if N.CANON != expected or N.ANALYTES != R.ANALYTES or N.TABLE_MAP != R.TABLE_MAP or N.OVERRIDES != R.OVERRIDES:
            raise Problem("the edit of scripts/registry.py did not produce the expected registry")

    transaction(mutate, f"Rename interference cause {folder}/{key}: {name} [{concept}]\n\n(through the manager app)")


def open_run(p, archive):
    """The run a session works on: the one to continue, or a new one that the archive tool opens
    now. Every session thus has a folder of its own before it starts."""
    if p.get("continue_run"):
        run_dir, d = find_archive_run(p["continue_run"])
        if not run_dir:
            raise Problem("This run is no longer in the archive.")
        return {"run_id": d["run_id"], "path": run_dir, "folder": os.path.relpath(run_dir, archive), "analyte": d.get("analyte"), "interferent": d.get("interferent")}
    scope = {k: str(p[k]) for k in ("sample_type", "date_range", "platforms") if p.get(k)}
    note = f"Repeats {p['repeat_of']}" if p.get("repeat_of") else ""
    try:
        answer = archive_tool(archive, "init-run", f"--analyte={p['analyte']}", f"--interferent={p['interferent']}", f"--aps-text={p['aps']}",
                              f"--scope={json.dumps(scope, ensure_ascii=False)}", f"--note={note}", timeout=60)
        run_dir = os.path.join(archive, answer["run_dir"])
        if not os.path.isfile(os.path.join(run_dir, "00_parameters.json")):
            raise ValueError("no run folder")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        raise Problem(f"The archive tool did not open a run folder ({type(e).__name__}). No session was started.")
    return {"run_id": answer["run_id"], "path": run_dir, "folder": os.path.relpath(run_dir, archive), "analyte": p["analyte"], "interferent": p["interferent"]}


def apply_research(p):
    if p.get("queue"):                               # there was no room when it was reviewed
        return apply_research_many({"searches": [{k: v for k, v in p.items() if k not in ("queue", "op")}]})
    with SESSIONS_LOCK:                              # counted and started in one step: never one session too many
        return start_research(p)


def start_research(p):
    may_start(p)
    if "_auto" not in p and p.get("continue_run"):   # started by the user: the manager's own count starts again
        auto_reset(p["continue_run"])
    cfg = load_config()
    archive = cfg["archive"]
    run = open_run(p, archive)
    SEARCH.begin(run["path"])
    sid = datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    # what this session is given for itself; nothing here is shared with another session
    work = os.path.join(RESEARCH_WORK, sid)
    os.makedirs(work, mode=0o700)
    scratch = tempfile.mkdtemp(prefix="eflm-led-", dir="/private/tmp" if os.path.isdir("/private/tmp") else None)
    mcp = os.path.join(work, "mcp.json")
    json.dump({"mcpServers": search_servers(run["path"])}, open(mcp, "w", encoding="utf-8"))
    os.chmod(mcp, 0o600)                               # the server definitions may hold keys
    log_path = os.path.join(RESEARCH_DIR, f"{sid}.jsonl")
    model = str(p.get("model") or "").strip()
    # The three skills belong to your Claude account and cannot be changed from here. The session
    # gets the manager's own copy of each, taken now from the copy on this Mac, with the
    # database's inclusion rules added; the account's skills stay as they are.
    skills_dir, skill = os.path.join(work, "skills"), None
    try:
        prepared = [] if os.environ.get("MANAGER_CLAUDE") else SKR.prepare(skills_dir)     # the test stand-in reads no skill
    except OSError as e:
        prepared = []
        log(f"The skills could not be copied ({e}); the session uses the skills of your account as they are.")
    blocking = [n for n in (SKR.current() or SKR.SETS[-1]).values() if SKR.personal_copy(n)]
    if blocking:
        log("You have your own copy of " + ", ".join(blocking) + " in ~/.claude/skills; it takes the place of the manager's copy, so the "
            f"session uses your skills as they are (it is started with /{fallback_skill()}). The inclusion rules are still given to the session in its instructions.")
    elif len(prepared) == 3:                         # all three, or none: a pipeline that calls an unprepared skill by name would not find it
        skill = prepared[0]                          # the pipeline of the set; it calls the other two by name
        log("The session uses the manager's copy of your skills (" + ", ".join(prepared) + "), with the inclusion rules of the database.")
    effort = str(p.get("effort") or "").strip()
    provider = DV.provider_of(model)
    env = dict(os.environ)
    env["PATH"] = ":".join([os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin", os.path.dirname(sys.executable), env.get("PATH", "")])
    env["TMPDIR"] = env["CLAUDE_CODE_TMPDIR"] = scratch
    env["EFLM_SEARCH_RUN"] = run["path"]              # for Antigravity, whose server list is shared by all sessions of the archive
    only = (archive, run["path"])
    if provider == "gemini":
        rt = DV.gemini_runtime(model)
        if rt == "agy":
            ag = agy_binary()
            if not ag:
                raise Problem("Antigravity CLI (agy) was not found on this Mac. Run manager/setup_antigravity.sh in Terminal and sign in with your Google AI Pro account.")
            DV.write_agy_mcp_config(archive, search_servers())
            env = DV.subscription_only_env(env)
            cmd = DV.agy_command(ag, research_prompt(p, archive, skill, provider="agy", skills_dir=skills_dir if skill else None, run=run, scratch=scratch), model, effort,
                                 research_writable(archive), protected=research_closed(archive), sandbox=sandbox_on(), only_run=only)
        else:
            gem = gemini_binary()
            if not gem:
                raise Problem("Gemini CLI was not found on this Mac. Install it (e.g. brew install gemini-cli) and try again.")
            gem_cfg = DV.write_gemini_settings(os.path.join(work, "gemini_settings.json"), search_servers(run["path"]), model=model, effort=effort)
            env = DV.subscription_only_env(env)
            env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
            env["GEMINI_CLI_SYSTEM_SETTINGS_PATH"] = gem_cfg
            cmd = [gem, "-p", research_prompt(p, archive, skill, provider="gemini", skills_dir=skills_dir if skill else None, run=run, scratch=scratch),
                   "--model", model, "--output-format", "stream-json", "--approval-mode", "yolo"]
            servers = search_servers()
            if servers:
                cmd += ["--allowed-mcp-server-names", ",".join(sorted(servers.keys()))]
            cmd = DV.google_cli_command(cmd, "gemini", research_writable(archive), protected=research_closed(archive), sandbox=sandbox_on(), only_run=only)
    else:
        cmd = [claude_binary(), "-p", research_prompt(p, archive, skill, provider="claude", run=run, scratch=scratch), "--output-format", "stream-json", "--verbose",
               "--mcp-config", mcp, "--strict-mcp-config", *(["--add-dir", skills_dir] if skill else []),
               "--allowed-tools", *RESEARCH_TOOLS, DV.edit_rule(run["path"]), DV.edit_rule(scratch)]
        if model:
            cmd += ["--model", model]
        if effort in DV.EFFORTS:
            cmd += ["--effort", effort]
        if sandbox_on():
            cmd += ["--settings", json.dumps(research_sandbox(archive, mcp, run["path"], scratch))]
    # a Claude session works in its run folder: the sandbox lets it write into its working folder
    proc = subprocess.Popen(cmd, cwd=run["path"] if provider == "claude" else archive, stdin=subprocess.DEVNULL, stdout=open(log_path, "w", encoding="utf-8"),
                            stderr=subprocess.STDOUT, env=env, start_new_session=True)     # outlives the manager
    DV.SPAWNED.add(proc.pid)
    save_session({"id": sid, "run_id": run["run_id"], "run_dir": run["folder"], "analyte": run["analyte"], "interferent": run["interferent"], "scratch": scratch,
                  "pid": proc.pid, "pstart": DV.proc_started(proc.pid), "params": {k: v for k, v in p.items() if k not in ("op",)}, "model": model, "effort": effort,
               "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "log": log_path})
    keep_awake(["-w", str(proc.pid)])
    for st in research_sessions():                   # the earlier sessions of this run: the new one takes their place
        if st["id"] != sid and not st["running"] and run["run_id"] in (st.get("run_id"), (st.get("params") or {}).get("continue_run")):
            forget_session(st)
    src = p.get("from_discovery")
    if isinstance(src, dict) and src.get("id") and not p.get("continue_run"):
        DV.note_handoff(src["id"], src.get("interferent", ""), p.get("analyte", ""), p.get("interferent", ""))
    BACKGROUND.pop(f"starting {p.get('analyte')} \u00b7 {p.get('interferent')}", None)
    log("The research session has started. Its progress is shown in the Research section.")
    log("You can close the manager; the session goes on and is shown again when you come back.")


def apply_research_many(p):
    """Several searches at once: each is put on the waiting list, and as many as there is room for start now."""
    for q in p["searches"]:
        queue_add(q)
    with AUTO_LOCK:
        n = queue_step()
    left = len(p["searches"]) - n
    if n:
        log(f"{n} session{'s have' if n != 1 else ' has'} started.")
    if left > 0:
        log(f"{left} {'are' if left != 1 else 'is'} on the waiting list and start{'s' if left == 1 else ''} by {'themselves' if left != 1 else 'itself'} when there is room, as long as the manager is open.")


def apply_refetch(p):
    archive = load_config()["archive"]
    run_dir, _ = find_archive_run(p["run_id"])
    if not run_dir:
        raise Problem("This run is no longer in the archive.")
    try:
        answer = archive_tool(archive, "retry", "--run-dir", os.path.relpath(run_dir, archive), timeout=60)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise Problem(f"The archive tool did not accept the request ({type(e).__name__}). Nothing was queued.")
    if not answer.get("ok"):
        raise Problem("The archive tool found no article of this run that could be tried again. Nothing was queued.")
    try:                                             # a request of the user: the manager's own count for this run starts again
        auto_reset(p["run_id"])
    except (OSError, ValueError):
        pass
    with AUTO_LOCK:
        records = refetch_load()
        records[p["run_id"]] = {"state": "fetching", "articles": answer.get("articles"), "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                                "model": str(p.get("model") or ""), "effort": str(p.get("effort") or "")}
        refetch_save(records)
    log(f"{answer.get('articles')} articles are in the download queue. Firefox takes them within a minute.")
    log("When the download is over, the manager lets a session read what is new. You can follow it in the Research section.")


def apply_research_stop(p):
    st = research_session(p.get("id"))
    if st["running"]:
        if not DV.end_process(st["pid"], st.get("pstart", "")):
            raise Problem("The session did not stop. Try again in a moment.")
        st["stopped"] = True
        save_session(st)
    log("The session was stopped. What it wrote so far is in the archive.")


def apply_discovery(p):
    DV.start(p, claude_binary(), search_servers(), sandbox=sandbox_on(), gemini=gemini_binary(), agy=agy_binary())
    log("The literature screening has started. Its progress is shown in the Literature screening section.")
    log("You can close the manager; the session goes on and is shown again when you come back.")


def apply_discovery_stop(p):
    DV.stop(p.get("id"))
    log("The session was stopped. What it found so far is kept; the search can be continued later.")


def apply_discovery_delete(p):
    target = DV.delete(p.get("id"))
    log(f"Moved to the Trash: {os.path.basename(target)}")


def apply_publish(_):
    if git("rev-parse", "--abbrev-ref", "HEAD", check=False).strip() != "main":
        raise Problem("This repository is not on the branch main. Nothing was sent.")
    still_clean()
    build_and_check()                                # what is sent has passed the checks as it is now
    stale = drop_regenerated()
    other = IA.changed_files()
    if "meta/row_ids.csv" in other:
        # the committed ledger does not hold the ids of the committed tables (a table was changed
        # outside the manager and committed without a build). Publishing would show ids the
        # repository does not record.
        raise Problem("The ledger of permanent row ids (meta/row_ids.csv) is not up to date with the tables that are committed: "
                      "a table was changed and committed without rebuilding. Nothing was sent. The rebuilt ledger is in the working "
                      "folder now; commit it (git add meta/row_ids.csv; git commit) and publish again.")
    if other:                                        # something else changed while the build ran: not ours to send or to undo
        raise Problem("A file changed while the data layer was being rebuilt (for example " + other[0] + "). Nothing was sent. "
                      "Commit or discard that change, then publish again.")
    log("Sending to GitHub ...")
    try:
        r = sh(["git", "push", "origin", "HEAD:main"], check=False, timeout=180)
    except subprocess.TimeoutExpired:
        raise Problem("GitHub did not answer within three minutes, so it is not known whether your changes arrived. They are still saved on this "
                      "Mac. Use Refresh in the Overview: it shows whether GitHub has them. If not, publish again.")
    if r.returncode != 0:
        raise Problem("The push failed; your changes are still saved on this Mac.\n" + r.stderr.strip()[-600:])
    fetch_origin(force=True)
    owner, repo = remote()
    log(f"GitHub is updated: https://github.com/{owner}/{repo}")
    if not shutil.which("gh"):
        log("The website updates in a few minutes (the gh command is not installed, so its progress cannot be shown here).")
        return
    log("GitHub now rebuilds the data and the website; this takes a few minutes. You can close this window and go on working: "
        "the Overview shows how the build ends.")
    threading.Thread(target=follow_website, args=(git("rev-parse", "HEAD").strip(),), daemon=True).start()


WEBSITE = {}                                        # the website build of the last publish: {"sha", "state", "text", "url"}


def follow_website(sha, every=10, minutes=20):
    """Watch the website build of a published commit, in the background. `state`: waiting (not
    started yet), building, done, failed, none (GitHub started no build), unknown (cannot be told)."""
    WEBSITE.clear()
    WEBSITE.update(sha=sha, state="waiting", text="Published. GitHub is about to rebuild the website.", url=None)

    def tell(state, text, url=None):
        if WEBSITE.get("sha") == sha:                # a later publish took this one's place
            WEBSITE.update(state=state, text=text, url=url or WEBSITE.get("url"))

    begun, answered = time.time(), 0.0
    while time.time() - begun < minutes * 60 and WEBSITE.get("sha") == sha:
        if STOPPING.wait(every):
            return
        try:
            r = sh(["gh", "run", "list", "--workflow", "pages.yml", "--limit", "10", "--json", "status,conclusion,headSha,url"], check=False, timeout=30)
            runs = json.loads(r.stdout) if r.returncode == 0 else None
        except (ValueError, OSError, subprocess.TimeoutExpired):
            runs = None
        if runs is None:                             # gh did not answer (no internet, not signed in): that says nothing about the build
            if time.time() - (answered or begun) > 120:
                tell("unknown", "Published. The website build cannot be followed: the gh command does not answer. Its progress is on the Actions page of the repository.")
            continue
        answered = time.time()
        run = next((x for x in runs if x["headSha"] == sha), None)
        if not run:
            if time.time() - begun > 120:
                tell("none", "Published. GitHub started no website build for this change, because it touches nothing the website shows.")
                return
        elif run["status"] != "completed":
            tell("building", "Published. The website is being rebuilt.", run["url"])
        elif run["conclusion"] == "success":
            tell("done", "Published. The website is updated.", run["url"])
            event("The website is updated", "The published changes are online.", "overview")
            return
        else:
            tell("failed", f"Published, but GitHub could not rebuild the website ({run['conclusion']}). It still shows the previous version.", run["url"])
            event("The website build failed", "Your data is on GitHub; the website still shows the previous version.", "overview", needs=True)
            return
    if WEBSITE.get("sha") == sha and WEBSITE["state"] in ("waiting", "building"):
        tell("unknown", f"Published. The website build had not ended after {minutes} minutes; look at the Actions page of the repository.")


def on_main():
    branch = git("rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
    if branch != "main":
        raise Problem(f"This repository is on the branch \"{branch}\", not on main. This works from main only.")


def rebuilt_as_committed():
    """Rebuild after the commit changed under us (pull, discard) and say what the build found.
    The commit that arrived is not changed here: a build that fails, or that would write the row
    id ledger differently, is reported, and the ledger is put back as committed so that the next
    operation is not refused for a change nobody made."""
    r = sh([PY, os.path.join(SCRIPTS, "build_all.py")], check=False, env=BUILD_ENV)
    drop_regenerated()
    if "meta/row_ids.csv" in IA.changed_files():
        git("checkout", "--", "meta/row_ids.csv")
        log("NOTE: the tables of this commit and its row id ledger (meta/row_ids.csv) do not agree: a table was changed without a build. "
            "The ledger was left as committed. Run a build and commit the ledger before the next change.")
    if r.returncode != 0:
        log("NOTE: the build of this commit did not pass its checks:\n" + (r.stdout + r.stderr).strip()[-600:])


def apply_discard(_):
    on_main()
    still_clean()
    keep_backup()
    log("What is discarded is kept on this Mac and can be brought back in \"Unpublished changes\".")
    git("reset", "--hard", "origin/main")
    log("Local changes discarded. Rebuilding ...")
    rebuilt_as_committed()
    log("This Mac now matches GitHub.")


def backups():
    """What was discarded or undone here and can be brought back, newest first."""
    out = []
    refs = git("for-each-ref", "--sort=-refname", "--count=10", "--format=%(refname)%09%(objectname)", "refs/manager-backup/", check=False)
    for line in refs.strip().splitlines():
        ref, sha = line.split("\t")
        subjects = git("log", "--format=%h  %s", f"HEAD..{sha}", check=False).strip().splitlines()
        if subjects:                                 # otherwise everything in it is part of the present state
            stamp = ref.rsplit("/", 1)[1]
            out.append({"ref": ref, "commits": subjects, "fits": sh(["git", "merge-base", "--is-ancestor", "HEAD", sha], check=False).returncode == 0,
                        "at": f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]}" if re.fullmatch(r"\d{8}-\d{6}(-\d+)?", stamp) else stamp})
    return out


def keep_backup():
    """Remember the present commit under a name of its own, so that what follows can be taken back."""
    name = ref = "refs/manager-backup/" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    k = 1
    while sh(["git", "rev-parse", "-q", "--verify", ref], check=False).returncode == 0:
        k += 1
        ref = f"{name}-{k}"
    git("update-ref", ref, "HEAD")
    return ref


def apply_undo_last(_):
    on_main()
    still_clean()
    if not git("log", "--format=%h", "origin/main..HEAD").strip():
        raise Problem("There is no unpublished change to undo.")
    subject = git("log", "-1", "--format=%s").strip()
    keep_backup()
    git("reset", "-q", "--hard", "HEAD~1")
    log(f"Undone: {subject}")
    log("It is kept on this Mac and can be brought back in \"Unpublished changes\". Rebuilding ...")
    rebuilt_as_committed()
    log("Done.")


def apply_restore_backup(p):
    on_main()
    still_clean()
    b = next((x for x in backups() if x["ref"] == p["ref"]), None)
    if not b or not b["fits"]:
        raise Problem("These changes can no longer be put back on top of the present state.")
    git("merge", "-q", "--ff-only", b["ref"])
    log(f"Brought back: {len(b['commits'])} change(s). Rebuilding ...")
    rebuilt_as_committed()
    log("Done. The changes are on this Mac again, not published.")


def apply_pull(_):
    on_main()
    still_clean()
    r = sh(["git", "pull", "--ff-only", "-q"], check=False, timeout=180)
    if r.returncode != 0:
        raise Problem("Could not update from GitHub:\n" + r.stderr.strip()[-600:])
    log("Updated. Rebuilding ...")
    rebuilt_as_committed()
    log("This Mac now has everything that is on GitHub.")


def source_print(path):
    """[file, sha-256] of the extraction table an import would read now."""
    _, src, _ = IA.resolve_source(path)
    return [src, hashlib.sha256(open(src, "rb").read()).hexdigest()]


def import_candidates():
    """Runs that can be imported together: new for the database, finished, of an analyte it has,
    with nothing that needs a person's answer. The others are listed with the reason."""
    fit, single = [], []
    for r in archive_runs():
        if r["status"] != "new":
            continue
        name = {"path": r["path"], "analyte": r.get("analyte") or r["topic"].split("__")[0], "interferent": r.get("interferent") or "", "run": r["run"]}
        try:
            p = run_proposal(r["path"])
            why = ("its extraction is not finished" if r.get("unfinished") else "its analyte is not in the database yet" if not p["analyte_folder"]
                   else "the database has evidence for this cause already" if r.get("cause_in_database")
                   else f"its table was deleted from the database on {p['deleted']}" if p["deleted"]
                   else f"{len(p['problems'])} of its cells cannot be read" if p["problems"] else "")
            if why:
                single.append(dict(name, why=why))
                continue
            key = p["interferent_key"]
            cause = next((c for c in p["causes"][p["analyte_folder"]] if c["key"] == key), None)
            sc = screening({"kind": "run", "path": r["path"], "analyte_folder": p["analyte_folder"], "interferent_key": key or p["new_key"], "concept": None if key else (p["concept_guess"] or p["new_key"])})
            scope = [x["row"] for x in sc["rows"] if any(e["code"] == "out_of_scope" for e in x["reject"] + x["check"])]
            if scope and any(not x["reject"] for x in sc["rows"] if x["row"] in scope):
                single.append(dict(name, why=f"{len(scope)} of its {p['rows']} rows may be true changes of the level, not wrong results (criterion 10)"))
                continue
            if sc["summary"]["rejected"] >= p["rows"]:
                single.append(dict(name, why="every row is rejected by an automatic criterion" + (" (out of scope)" if scope else "")))
                continue
            fit.append(dict(name, table=p["table"], rows=p["rows"], analyte_folder=p["analyte_folder"], interferent_key=key or p["new_key"], new_cause=not key,
                            interferent_name=cause["name"] if cause else p["new_name"], concept=cause["concept"] if cause else p["concept_guess"] or p["new_key"],
                            component=next(a["component"] for a in p["analytes"] if a["folder"] == p["analyte_folder"]), aps=r.get("aps"),
                            rejects=[{"row": x["row"], "criteria": "; ".join(f"{e['no']} {e['code']}" for e in x["reject"]),
                                      "reason": " | ".join(e["detail"] for e in x["reject"]), "decided": "automatic"} for x in sc["rows"] if x["reject"]],
                            to_check=sc["summary"]["to_check"]))
        except (Problem, IA.Stop, KeyError, StopIteration) as e:
            single.append(dict(name, why=clip(e, 200)))
    concepts = sorted({c for a in IA.load_registry().CANON.values() for _, c in a.values()})
    return {"runs": fit, "single": single, "concepts": concepts}


def apply_import_many(p):
    """Several runs in one step: every table is written, then one build checks them all, and one
    commit saves them. If anything fails, none of them is imported."""
    for r in p["runs"]:
        if source_print(r["path"]) != r["_source"]:
            raise Problem(f"The extraction table of {os.path.basename(r['path'])} changed after the plan was made. Nothing was imported. Make a new plan.")

    def mutate():
        own = set()
        for r in p["runs"]:
            log(f"{r['analyte_folder']} \u00b7 {r['interferent_name']}")
            own |= import_own_files(r)
            x = sh([PY, os.path.join(SCRIPTS, "import_archive.py"), *importer_args({k: v for k, v in r.items() if k != "component"}), "--write-only"], check=False, env=BUILD_ENV)
            if x.returncode != 0:
                raise Problem("This run could not be imported, so none of them was:\n" + (x.stdout + x.stderr).strip()[-800:])
            log("  " + next((l[8:] for l in x.stdout.splitlines() if l.startswith("WRITTEN ")), "written"))
        return own

    n = len(p["runs"])
    transaction(mutate, f"Add evidence: {n} runs ({', '.join(sorted({r['analyte_folder'] for r in p['runs']}))})\n\n"
                + "\n".join(f"{r['analyte_folder']} / {r['interferent_name']}: {os.path.basename(r['_source'][0])}" for r in p["runs"]))


def import_own_files(p):
    """The files this import changes itself (an unknown analyte folder: every file in its database folder)."""
    dest = re.sub(r"_extraction_table_v\d+\.csv$", "_extraction_table.csv", os.path.basename(source_print(p["path"])[0]))
    folder = p.get("analyte_folder") or run_proposal(p["path"])["analyte_folder"] or ""
    return IA.import_files(folder, dest)


def apply_import(p):
    still_clean()
    # the plan (and the rows ticked for rejection, which are row numbers) belongs to the table as
    # it was when the plan was made: a newer version, or changed rows, need a new plan
    if p.get("_source") and source_print(p["path"]) != p["_source"]:
        raise Problem("The extraction table of this run changed after the plan was made (a research session may still be writing it). "
                      "Nothing was imported. Open the run again, screen it again and make a new plan.")
    journal_write("Import from the archive")
    r = subprocess.Popen([PY, "-u", os.path.join(SCRIPTS, "import_archive.py"), *importer_args(p), "--commit-only"],
                         cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=BUILD_ENV)
    for line in r.stdout:
        if not line.startswith("warning:"):
            log(line.rstrip())
    if r.wait() != 0:
        # the importer undoes its own changes, but not when it fails after staging them
        if IA.changed_files():
            ok = rollback(foreign_files(import_own_files(p)))        # what somebody else changed meanwhile is not undone
            if ok:
                journal_clear()
            raise Problem("The import did not complete. " + ("Nothing was changed." if ok else "The repository could not be fully restored (see above)."))
        journal_clear()
        raise Problem("The import did not complete. Nothing was changed.")
    journal_clear()
    if p.get("add_only"):
        _, src, _ = IA.resolve_source(p["path"])
        total = len(list(csv.DictReader(io.StringIO(IA.read_table(src, header())[0], newline=""))))
        left, out = len(p.get("leave_out") or []), len(p.get("rejects") or [])
        taken_save(p["path"], total - left - out, left)


def apply_recover(p):
    j = interrupted(during_job=True)
    if not j:
        log("Nothing to restore: the repository is at its last commit.")
        return
    log(f"Interrupted operation: {j['title']} (started {j['started'].replace('T', ' ')[:16]})")
    if not rollback():
        raise Problem("The repository could not be fully restored.")
    journal_clear()


APPLY = {"import": apply_import, "change_table": apply_change_table, "delete_table": apply_delete_table,
         "reject_rows": apply_reject_rows, "edit_analyte": apply_edit_analyte, "delete_analyte": apply_delete_analyte,
         "rename_cause": apply_rename_cause, "research": apply_research, "research_stop": apply_research_stop, "refetch": apply_refetch,
         "discovery": apply_discovery, "discovery_stop": apply_discovery_stop, "discovery_delete": apply_discovery_delete,
         "publish": apply_publish, "discard": apply_discard, "pull": apply_pull, "recover": apply_recover,
         "undo_last": apply_undo_last, "restore_backup": apply_restore_backup, "research_many": apply_research_many,
         "import_many": apply_import_many}


def start(token):
    p = PLANS.pop(token, None)
    if not p:
        raise Problem("This plan is no longer valid (the data changed or another plan was made). Review the operation again.")
    session_op = p["op"] in SESSION_OPS
    if not session_op and p.get("head") and git("rev-parse", "HEAD", check=False).strip() != p["head"]:
        raise Problem("The repository moved to another commit since this plan was made, so its row numbers and files may no longer "
                      "be the ones you reviewed. Nothing was done. Review the operation again.")
    if session_op:
        if not SESSION_OP_LOCK.acquire(timeout=20):
            raise Problem("Another session is just being started or stopped. Try again in a moment.")
        return run_job(SESSION_JOB, p, SESSION_OP_LOCK.release)
    if not LOCK.acquire(blocking=False):
        raise Problem("Another operation is still running.")
    try:                                             # a second manager working on the same repository
        global REPO_LOCK
        REPO_LOCK = open(lock_path(), "a")
    except OSError as e:
        LOCK.release()
        raise Problem(f"The lock file of this repository could not be opened ({e}). Nothing was done.")
    try:
        fcntl.flock(REPO_LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        REPO_LOCK.close()
        LOCK.release()
        raise Problem("Another copy of the manager is still working on this repository (for example an operation that was running "
                      "when the app was closed). It finishes by itself; try again in a moment.")

    def release():
        _fetch["at"] = 0
        try:
            fcntl.flock(REPO_LOCK, fcntl.LOCK_UN)
            REPO_LOCK.close()
        except (OSError, AttributeError):
            pass
        LOCK.release()

    return run_job(JOB, p, release)


def run_job(job, p, release):
    """Carry the operation out in a thread of its own; `job` is what the interface follows."""
    job.update(id=secrets.token_hex(6), status="running", log=[], result=None, title=p["op"])

    def work():
        _worker.job = job
        status = "failed"
        try:
            APPLY[p["op"]](p["params"])
            status = "done"
        except (Problem, IA.Stop) as e:
            log("")
            log(str(e))
        except subprocess.TimeoutExpired as e:
            log("")
            log(f"No answer within {int(e.timeout)} seconds from: {' '.join(map(str, e.cmd[:3])) if isinstance(e.cmd, (list, tuple)) else e.cmd}")
        except Exception as e:                       # never leave the interface waiting
            log("")
            log(f"Unexpected error: {e!r}")
            note_error(f"operation {p['op']}", e)
        finally:
            release()                                # before the status: who sees "done" can start the next one
            job["status"] = status
            if STOPPING.is_set() and not any(j["status"] == "running" for j in (JOB, SESSION_JOB)):
                os._exit(0)                          # the app quit while this ran: it is finished now

    threading.Thread(target=work, daemon=True).start()
    return {"job": job["id"]}


# ----------------------------------------------------------------------------- http
TOKEN = secrets.token_urlsafe(18)
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def authorised(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost") and secrets.compare_digest(self.headers.get("X-Token") or "", TOKEN)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        if not url.path.startswith("/api/"):
            name = "index.html" if url.path in ("/", "") else url.path.lstrip("/")
            path = os.path.normpath(os.path.join(UI, name))
            if not path.startswith(UI) or not os.path.isfile(path):
                return self.send(404, b"not found", "text/plain")
            return self.send(200, open(path, "rb").read(), TYPES.get(os.path.splitext(path)[1], "application/octet-stream"))
        if not self.authorised():
            return self.send(403, {"error": "not authorised"})
        try:
            if url.path == "/api/state":
                return self.send(200, state(fresh=q.get("fresh") == "1", quick=q.get("quick") == "1"))
            if url.path == "/api/events":            # what happened since event n (the app turns it into notifications)
                return self.send(200, {"events": [e for e in EVENTS if e["n"] > int(q.get("after") or 0)], "last": EVENTS[-1]["n"] if EVENTS else 0,
                                       "needs_you": len(NEEDS_YOU)})
            if url.path == "/api/database":
                return self.send(200, database())
            if url.path == "/api/table":
                return self.send(200, table(q["analyte"], q["file"]))
            if url.path == "/api/archive":
                return self.send(200, archive_runs())
            if url.path == "/api/run":
                return self.send(200, run_proposal(q["path"]))
            if url.path == "/api/specimen":
                return self.send(200, {"text": SC.accepted_specimens(q.get("system", ""))})
            if url.path == "/api/research":
                return self.send(200, research_view())
            if url.path == "/api/discovery":
                out = DV.view(q.get("id"), claude_binary(), search_servers())
                out["ready"].update(signed_in=claude_auth()["signed_in"], signin=signin_state(),
                                    gemini=bool(gemini_binary()), gemini_signed_in=gemini_auth()["signed_in"],
                                    agy=bool(agy_binary()), agy_signed_in=agy_auth()["signed_in"])
                out["gemini_quota"] = DV.agy_quota(refresh=False)
                out["researching"] = [st["run_id"] for st in running_sessions() if st.get("run_id")]
                return self.send(200, out)
            if url.path == "/api/quota/gemini":
                return self.send(200, DV.agy_quota(refresh=q.get("fresh") == "1") or {"windows": []})
            if url.path == "/api/models":
                return self.send(200, known_models())
            if url.path == "/api/import_candidates":
                return self.send(200, import_candidates())
            if url.path == "/api/content_report":
                return self.send(200, content_report(q.get("check")))
            if url.path == "/api/find_row":
                return self.send(200, find_row(q.get("id")))
            if url.path == "/api/retractions":
                return self.send(200, retraction_view())
            if url.path == "/api/screen_all":
                return self.send(200, screening_all())
            if url.path == "/api/job":
                job = SESSION_JOB if q.get("id") and q["id"] == SESSION_JOB["id"] else JOB
                return self.send(200, {k: job[k] for k in ("id", "status", "log", "title")})
            return self.send(404, {"error": "unknown address"})
        except (Problem, IA.Stop) as e:
            return self.send(400, {"error": str(e)})
        except Exception as e:
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})

    def do_POST(self):
        if not self.authorised():
            return self.send(403, {"error": "not authorised"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/api/plan":
                return self.send(200, plan(body))
            if self.path == "/api/models/check":
                if not claude_binary():
                    raise Problem("Claude Code was not found.")
                check_models()
                return self.send(200, known_models())
            if self.path == "/api/discovery/export":
                path = DV.export(body.get("id"), body.get("kind"))
                reveal(path)
                return self.send(200, {"path": path, "name": os.path.basename(path), "folder": os.path.dirname(path)})
            if self.path == "/api/discovery/reveal":
                reveal(DV.run_dir(body.get("id")))
                return self.send(200, {})
            if self.path == "/api/screen":
                return self.send(200, screening(body))
            if self.path == "/api/signin":            # start Claude Code's own sign-in; the user finishes it in the browser
                return self.send(200, start_signin())
            if self.path == "/api/research/continue_now":
                continue_now(body.get("id"))
                return self.send(200, research_view())
            if self.path == "/api/new_rows":
                return self.send(200, new_rows(body))
            if self.path == "/api/set_aside":        # the screening leaves no row of this run: nothing is imported
                _, src, _ = IA.resolve_source(body["path"])
                n = IA.read_table(src, header())[1]
                taken_save(body["path"], 0, n, "Out of scope: true changes of the level, not wrong results." if body.get("out_of_scope") else "Every row was rejected at the screening.")
                return self.send(200, {"ok": True})
            if self.path == "/api/taken":            # nothing of this run is new: do not list it as waiting any more
                r = new_rows(body)
                taken_save(body["path"], 0, r["summary"]["rows"])
                return self.send(200, {"ok": True})
            if self.path == "/api/research/auto":    # switch the manager's own continuing off or on for the current run
                run = session_view(research_session(body.get("id"))).get("run") or {}
                if not run.get("run_id"):
                    raise Problem("There is no run to continue.")
                auto_save(dict(auto_record(run["run_id"]), run_id=run["run_id"], off=bool(body.get("off"))))
                return self.send(200, research_view())
            if self.path == "/api/draft":
                draft_save(body)
                return self.send(200, {})
            if self.path == "/api/restart":          # the app starts the back end again, with the program as it is on disk now
                if not IN_APP:
                    raise Problem("Quit the manager and open it again.")
                if any(j["status"] == "running" for j in (JOB, SESSION_JOB)):
                    raise Problem("An operation is still running. Restart when it has finished.")
                self.send(200, {})
                threading.Timer(0.3, os.kill, (os.getpid(), signal.SIGTERM)).start()
                return None
            if self.path == "/api/retractions":
                start_retraction_check()
                return self.send(200, retraction_view())
            if self.path == "/api/research/restore":      # put a session back that was taken off the list a moment ago
                restore_session(str(body.get("id") or ""))
                return self.send(200, research_view())
            if self.path == "/api/untake":           # take "nothing to add" back
                taken_forget(body["path"])
                return self.send(200, {"ok": True})
            if self.path == "/api/research/unqueue":
                queue_remove(str(body.get("id") or ""))
                return self.send(200, research_view())
            if self.path == "/api/research/remove":  # take an ended session off the list; the archive is not touched
                with AUTO_LOCK:
                    gone = research_session(body.get("id"))
                    forget_session(gone)
                    FORGOTTEN[gone["id"]] = gone
                return self.send(200, research_view())
            if self.path == "/api/apply":
                return self.send(200, start(body.get("token", "")))
            if self.path == "/api/config":
                cfg = load_config()
                path = os.path.expanduser(str(body.get("archive", "")).strip())
                if not os.path.isdir(path):
                    raise Problem(f"folder not found: {path}")
                cfg["archive"] = path
                save_config(cfg)
                return self.send(200, cfg)
            return self.send(404, {"error": "unknown address"})
        except (Problem, IA.Stop) as e:
            return self.send(400, {"error": str(e)})
        except Exception as e:
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args()
    try:
        import pyarrow  # noqa: F401
    except ImportError:
        sys.exit("pyarrow is not installed for this Python. Start the manager with the project's environment: .venv/bin/python manager/server.py")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    def on_term(signum, frame):
        # The app sends this when it quits. An operation that is changing the repository is
        # allowed to finish (or to roll back) first; the back end then ends by itself.
        if any(j["status"] == "running" for j in (JOB, SESSION_JOB)):
            STOPPING.set()
            if any(j["status"] == "running" for j in (JOB, SESSION_JOB)):      # its worker ends the process when it is done
                return
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, on_term)
    # the watch that continues a research run by itself (not with the tests' stand-in for Claude Code, unless asked for)
    if not os.environ.get("MANAGER_CLAUDE") or os.environ.get("MANAGER_AUTO") == "1":
        threading.Thread(target=auto_watch, daemon=True).start()
    print(f"URL http://127.0.0.1:{server.server_address[1]}/#t={TOKEN}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
