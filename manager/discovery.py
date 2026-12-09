"""Literature screening: which things interfere with an analyte?

The search is done by Claude Code with the maintainer's own skill
"laboratory-interference-discovery": given only an analyte, it searches PubMed and Crossref
(through their MCP servers) and writes an inventory of every reported interference, each backed
by its sources with citation, PMID and DOI. The manager starts that session unattended, shows
its progress, and turns the result into files to download (CSV and XLSX).

Nothing here touches the database, GitHub, the website or the literature archive. Each search
has its own folder under the manager's settings folder. Only the Python standard library is used.
"""
import collections, csv, datetime, glob, json, os, re, shutil, signal, subprocess, sys, threading, zipfile
from xml.sax.saxutils import escape

CONFIG_DIR = os.environ.get("MANAGER_CONFIG_DIR") or os.path.expanduser("~/Library/Application Support/EFLM-LED-Manager")
DIR = os.path.join(CONFIG_DIR, "discovery")
SKILL_NAME = "laboratory-interference-discovery"
MODES = {"quick": "Fast search", "deep": "Deep search"}
EFFORTS = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra high", "max": "Maximum"}   # Claude Code's --effort levels
COLUMNS = ["Interferent", "Category", "Testing phase", "Mechanism", "Direction of effect", "Affected method/platform",
           "Reported effect", "Sample type", "Evidence type", "Citation", "PMID", "DOI", "Found in", "Data source"]
RUN_ID = re.compile(r"\d{8}-\d{6}_[a-z0-9-]+")
# what the unattended session may use: files, the two search servers and a list of shell commands
# the skill's scripts need. This is a list of tools, not a sandbox: python3 can run any code.
TOOLS = ["Read", "Glob", "Grep", "Skill", "Agent", "Task", "TodoWrite",          # writing is granted per folder, see edit_rule()
         "mcp__pubmed-search__pubmed_search", "mcp__pubmed-search__pubmed_get_article",
         "mcp__crossref-search__crossref_search", "mcp__crossref-search__crossref_get_work"] + [
         f"Bash({c}:*)" for c in ("python3", "sleep", "ls", "cat", "head", "tail", "grep", "wc", "find", "mkdir", "cp", "date", "echo")]


class Problem(Exception):
    """Something the user has to know about; shown as it is."""


def clip(s, n=160):
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


# ----------------------------------------------------------------------------- the skill
def skill_dir():
    """Where the skill's files are on this Mac: the copy Claude keeps for Claude Code, else the
    newest copy that the Claude desktop app has unpacked. None when it is not installed."""
    home = os.path.expanduser("~")
    found = []
    override = os.environ.get("MANAGER_DISCOVERY_SKILL")
    if override:
        found.append(override)
    else:
        found.append(os.path.join(home, ".claude", "skills", SKILL_NAME))
        rest = []
        for pattern in (os.path.join(home, ".claude", "skills", "*", SKILL_NAME),
                        os.path.join(home, ".claude", "plugins", "**", "skills", SKILL_NAME),
                        os.path.join(home, "Library", "Application Support", "Claude", "local-agent-mode-sessions", "*", "*", "rpm", "*", "skills", SKILL_NAME)):
            rest += glob.glob(pattern, recursive=True)
        rest.sort(key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0, reverse=True)
        found += rest
    for d in found:
        if os.path.isfile(os.path.join(d, "SKILL.md")) and os.path.isfile(os.path.join(d, "scripts", "coverage_check.py")):
            return d
    return None


def category_order(skill):
    ids = []
    try:
        for line in open(os.path.join(skill or "", "references", "interference_taxonomy.md"), encoding="utf-8"):
            m = re.match(r"^\|\s*([A-Z]{3,4}-[A-Z]+)\s*\|", line)
            if m and m.group(1) not in ids:
                ids.append(m.group(1))
    except OSError:
        pass
    return {c: i for i, c in enumerate(ids)}


def ready(claude, servers):
    skill = skill_dir()
    return {"claude": bool(claude), "pubmed": "pubmed-search" in servers, "crossref": "crossref-search" in servers,
            "skill": skill, "ok": bool(claude) and "pubmed-search" in servers and "crossref-search" in servers and bool(skill)}


# ----------------------------------------------------------------------------- runs
def run_dir(rid):
    if not RUN_ID.fullmatch(str(rid or "")):
        raise Problem("unknown search")
    d = os.path.join(DIR, rid)
    if not os.path.isfile(os.path.join(d, "session.json")):
        raise Problem("This search no longer exists.")
    return d


def load_session(d):
    st = json.load(open(os.path.join(d, "session.json"), encoding="utf-8"))
    last = st["attempts"][-1] if st.get("attempts") else {}
    alive = False
    if last.get("pid"):
        alive = proc_alive(last["pid"], last.get("pstart", ""))
    st["running"] = alive and not st.get("stopped")
    return st


def save_session(d, st):
    tmp = os.path.join(d, "session.json.tmp")
    json.dump({k: v for k, v in st.items() if k != "running"}, open(tmp, "w", encoding="utf-8"), indent=1)
    os.replace(tmp, os.path.join(d, "session.json"))


_streams = {}
_lock = threading.RLock()

# ----------------------------------------------------------------------------- plan usage
# Claude Code reports how full the account's usage windows are while a session runs. The last
# report is kept, with the time it was made: between sessions nothing newer can be known.
QUOTA = os.path.join(CONFIG_DIR, "quota.json")
WINDOWS = [("five_hour", "5-hour window"), ("seven_day", "7-day window")]
_quota = {}


def note_quota(info, at):
    if not isinstance(info, dict) or not isinstance(info.get("unifiedWindows"), dict) or not at:
        return
    if not _quota:
        try:
            _quota.update(json.load(open(QUOTA, encoding="utf-8")))
        except (OSError, ValueError):
            pass
    if str(at) <= str(_quota.get("at", "")):
        return
    windows = []
    for key, label in WINDOWS:
        w = info["unifiedWindows"].get(key)
        if isinstance(w, dict) and isinstance(w.get("utilization"), (int, float)):
            reset = w.get("resetsAt")
            windows.append({"key": key, "label": label, "percent": round(w["utilization"] * 100),
                            "resets": datetime.datetime.fromtimestamp(reset).astimezone().isoformat(timespec="minutes") if isinstance(reset, (int, float)) else None,
                            "status": w.get("status")})
    if not windows:
        return
    _quota.clear()
    _quota.update({"at": str(at), "status": info.get("status"), "windows": windows})
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        json.dump(_quota, open(QUOTA, "w", encoding="utf-8"))
    except OSError:
        pass


def quota():
    """The last usage report: [{label, percent, resets}], when it was made, and a window that
    has reset since then is shown as such instead of with its old figure."""
    with _lock:
        if not _quota:
            try:
                _quota.update(json.load(open(QUOTA, encoding="utf-8")))
            except (OSError, ValueError):
                return None
        out = json.loads(json.dumps(_quota))
    now = datetime.datetime.now().astimezone()
    try:
        at = datetime.datetime.fromisoformat(out["at"].replace("Z", "+00:00")).astimezone()
        out["at"] = at.isoformat(timespec="minutes")
        out["minutes_ago"] = max(0, round((now - at).total_seconds() / 60))
    except (ValueError, KeyError):
        out["minutes_ago"] = None
    for w in out.get("windows", []):
        try:
            w["reset_passed"] = bool(w["resets"]) and datetime.datetime.fromisoformat(w["resets"]) <= now
        except ValueError:
            w["reset_passed"] = False
    return out


def read_stream(path):
    """The messages and tool calls of one Claude Code session, and how it ended."""
    with _lock:
        return _read_stream(path)


def _read_stream(path):
    # a deep search writes a very long log and the view asks every few seconds: only what was
    # added since the last call is read
    c = _streams.get(path)
    try:
        size = os.path.getsize(path)
    except OSError:
        return [], None
    if not c or size < c["pos"]:
        c = _streams[path] = {"pos": 0, "lines": [], "result": None}
    lines, result = c["lines"], c["result"]
    try:
        with open(path, "rb") as fh:
            fh.seek(c["pos"])
            chunk = fh.read()
        end = chunk.rfind(b"\n") + 1                       # an unfinished last line waits for the next call
        c["pos"] += end
        # split on the line feed only: publisher text holds other Unicode line separators, which
        # JSON does not escape, and splitlines() would cut one event in two
        for raw in chunk[:end].decode("utf-8", errors="replace").split("\n"):
            raw = raw.strip()
            if not raw:
                continue
            try:
                ev = json.loads(raw)
            except ValueError:
                if not raw.startswith("[mcp-sdk]"):
                    lines.append(raw[:300])
                continue
            if not isinstance(ev, dict):
                continue
            if ev.get("type") == "assistant":
                content = (ev.get("message") or {}).get("content") if isinstance(ev.get("message"), dict) else None
                for block in content if isinstance(content, list) else []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and str(block.get("text") or "").strip():
                        lines.append(str(block["text"]).strip())
                    elif block.get("type") == "tool_use":
                        inp = block.get("input") if isinstance(block.get("input"), dict) else {}
                        detail = inp.get("command") or inp.get("query") or inp.get("pmid") or inp.get("doi") or inp.get("file_path") or inp.get("description") or ""
                        lines.append(f"→ {str(block.get('name', 'tool')).replace('mcp__', '')}: {clip(str(detail).replace(chr(10), ' '))}")
            elif ev.get("type") == "result":
                result = {"ok": not ev.get("is_error"), "text": ev.get("result", ""), "turns": ev.get("num_turns"),
                          "cost_usd": ev.get("total_cost_usd"), "minutes": round((ev.get("duration_ms") or 0) / 60000, 1)}
            elif ev.get("type") == "rate_limit_event":
                try:
                    note_quota(ev.get("rate_limit_info"), ev.get("written_at"))
                except Exception:                  # an odd usage event must not hide the rest of the log
                    pass
    except OSError:
        pass
    del lines[:-600]
    c["result"] = result
    return list(lines), result


_last_good = {}


def _json(path):
    """A working file of the session; while it is being rewritten the last good copy is used."""
    try:
        data = json.load(open(path, encoding="utf-8"))
        _last_good[path] = data
        return data
    except (OSError, ValueError):
        return _last_good.get(path)


PIPELINE = [("screening", "Literature search"), ("download", "Full texts"), ("conversion", "PDF to text"),
            ("extraction", "Extraction"), ("report", "Report")]


def pipeline_completion(run, state):
    """How far a Research run is, counted in the five stages of the pipeline. While the download
    runs it counts by its files. Once the pipeline has closed the download, the stage is done even
    when some full texts could not be obtained (a paper with no full text anywhere will never
    arrive); what is missing is said in the step's note instead of holding the bar back."""
    run = run or {}
    steps, total = [], 0.0
    for key, label in PIPELINE:
        status = str(run.get("stages", {}).get(key) or "")
        part = 1.0 if status.startswith("completed") else 0.0
        step = {"label": label, "done": int(part), "total": 1}
        if key == "download" and run.get("total"):
            got, all_ = run.get("downloaded") or 0, run["total"]
            if part and got < all_:
                why = [f"{n} {text}" for n, text in ((run.get("no_fulltext"), "with no full text at any source"),
                                                     (run.get("failed"), "could not be fetched")) if n]
                step["note"] = f"{got} of {all_} obtained" + (" · " + " · ".join(why) if why else "")
            elif not part:
                part = min(1.0, got / all_)
                step.update(done=got, total=all_)
        if key == "report" and re.search(r"report ready", str(run.get("status") or "")):
            part, step["done"] = 1.0, 1
        steps.append(step)
        total += part
    return {"percent": 100 if state == "done" and total == len(PIPELINE) else min(99, round(100 * total / len(PIPELINE))), "steps": steps}


SPAWNED = set()                    # pids of sessions this manager process started (its own children)
PS_ENV = dict(os.environ, LC_ALL="C", LANG="C", TZ="UTC")       # the same text whatever the locale or time zone


def _ps(pid, field):
    try:
        return subprocess.run(["ps", "-o", field + "=", "-p", str(int(pid))], capture_output=True, text=True, timeout=5, env=PS_ENV).stdout.strip()
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return ""


def proc_started(pid):
    """When the process with this pid started, as ps prints it ('' when there is none). A pid is
    reused by the system, so a pid alone does not identify a session; pid and start time do."""
    return _ps(pid, "lstart")


def proc_alive(pid, started=""):
    """Is the session we started still running? `started` is what proc_started gave at its start;
    sessions recorded before that was kept are judged by the pid alone."""
    if not pid:
        return False
    if pid in SPAWNED:                             # only our own children: a reused pid may be another child of ours
        try:
            if os.waitpid(pid, os.WNOHANG)[0] == pid:
                SPAWNED.discard(pid)               # it has ended and is released
                return False
        except OSError:
            SPAWNED.discard(pid)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    now = proc_started(pid)
    if not now:
        return False
    if started:
        if now == started:
            return True
        # a session started by a version that recorded the start time in the local time zone and
        # language: compare once more the way that version read it
        try:
            old = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True, timeout=5).stdout.strip()
        except (OSError, ValueError, subprocess.SubprocessError):
            old = ""
        return bool(old) and old == started
    # recorded without a start time (an older manager, or ps gave nothing): it is our session only
    # if that pid is a Claude Code process
    return "claude" in _ps(pid, "command").lower()


def end_process(pid, started="", patience=6.0):
    """Ask the session's process group to end, wait for it, and force it when it does not.
    Returns True when it is gone. Never signals a pid that now belongs to another program."""
    import time
    if not proc_alive(pid, started):
        return True
    for sig, wait in ((signal.SIGTERM, patience), (signal.SIGKILL, 3.0)):
        try:
            os.killpg(pid, sig)
        except OSError:
            pass
        until = time.time() + wait
        while time.time() < until:
            if not proc_alive(pid, started):
                return True
            time.sleep(0.2)
    return not proc_alive(pid, started)


# Keys, tokens and the browsers' sign-ins: closed to an unattended session for reading. The list
# names the usual places; a secret kept somewhere else on this Mac is not covered by it.
SECRET_PLACES = ["~/.ssh", "~/.aws", "~/.gnupg", "~/.config/gh", "~/.netrc", "~/Library/Keychains",
                 "~/Library/Application Support/Claude/claude_desktop_config.json",
                 "~/.git-credentials", "~/.config/git/credentials", "~/.config/gcloud", "~/.azure", "~/.kube", "~/.docker",
                 "~/.npmrc", "~/.pypirc", "~/.claude/.credentials.json", "~/.claude.json",
                 "~/Library/Application Support/Firefox", "~/Library/Application Support/Google/Chrome",
                 "~/Library/Safari", "~/Library/Cookies"]


def sandbox_settings(writable=(), unsandboxed=(), protected=(), unreadable=()):
    """Settings that confine one unattended session (passed with --settings).

    Shell commands run in Claude Code's own sandbox (on macOS the system's Seatbelt): they can
    write only into the working folder, the folders given with --add-dir, the temporary folder
    and `writable`, never into `protected`; they have no network access. `unsandboxed` are
    command patterns that run outside it (a trusted local program that has to reach elsewhere).
    The same `protected` folders are closed to the file-editing tools, and `unreadable` paths
    (keys, the search servers' definitions) to the reading tool and to shell commands alike.
    The search servers are separate processes and are not affected."""
    ab = lambda p: os.path.expanduser(p)
    rule = lambda tool, p, tree: f"{tool}(/{ab(p)}{'/**' if tree else ''})"          # "//abs/path/**"
    unreadable = list(unreadable) + SECRET_PLACES
    return {"sandbox": {"enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
                        "excludedCommands": list(unsandboxed),
                        "filesystem": {"allowWrite": list(writable), "denyWrite": [ab(p) for p in protected],
                                       "denyRead": [ab(p) for p in unreadable]},
                        "network": {"allowedDomains": []}},
            "permissions": {"deny": [rule("Edit", p, True) for p in protected]
                            + [r for p in unreadable for r in (rule("Read", p, False), rule("Read", p, True))]}}


def edit_rule(folder):
    """The --allowed-tools entry that lets the file-editing tools (Write, Edit) work inside one
    folder and nowhere else. A bare "Write" would let them write anywhere on the Mac."""
    return f"Edit(/{os.path.abspath(folder)}/**)"


def evidence_rows(d):
    """evidence.csv as a list of dicts; rows that do not have the 14 columns are left out."""
    path = os.path.join(d, "evidence.csv")
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            header = [h.strip() for h in next(reader, [])]
            if header != COLUMNS:
                return [], (f"evidence.csv does not have the expected columns" if header else None)
            rows = [dict(zip(COLUMNS, (c.strip() for c in r))) for r in reader if len(r) == len(COLUMNS)]
        return rows, None
    except OSError:
        return [], None
    except (csv.Error, UnicodeDecodeError) as e:
        return [], f"evidence.csv cannot be read: {e}"


def progress(d):
    out = {"pubmed": None, "crossref": None, "rounds": None, "interferents": None, "screened": None, "works": None, "evidence": None}
    log = _json(os.path.join(d, "search_log.json"))
    if isinstance(log, dict):
        qs = [q for q in (log.get("queries") if isinstance(log.get("queries"), list) else []) if isinstance(q, dict)]
        out["pubmed"] = sum(1 for q in qs if str(q.get("db", "")).lower() == "pubmed")
        out["crossref"] = sum(1 for q in qs if str(q.get("db", "")).lower() == "crossref")
        rounds = [q.get("round") for q in qs if isinstance(q.get("round"), int)]
        out["rounds"] = max(rounds) if rounds else None
        out["interferents"] = len(log["interferents"]) if isinstance(log.get("interferents"), (list, dict)) else None
        out["screened"] = sum(q.get("screened") or 0 for q in qs if isinstance(q.get("screened"), (int, float)))
    merged = _json(os.path.join(d, "merged.json"))
    if isinstance(merged, dict) and isinstance(merged.get("summary"), dict):
        out["works"] = merged["summary"].get("unique_works")
    rows, _ = evidence_rows(d)
    if rows:
        out["evidence"] = len(rows)
    return out


def work_key(r):
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", r["DOI"].strip().lower())
    if doi and doi != "none":
        return doi
    return r["PMID"].strip() if r["PMID"].strip().isdigit() else r["Citation"].strip().lower()


DIRECTION_ORDER = ["↑", "↓", "↑/↓", "↔", "not reported"]


def tables(rows, skill=None):
    """The inventory (one row per interferent), the evidence rows with reference numbers and the
    numbered reference list. Ordered as the skill's own report: category, interferent, citation."""
    order = category_order(skill)
    rows = sorted(rows, key=lambda r: (order.get(r["Category"], 999), r["Category"], r["Interferent"].lower(), r["Citation"].lower()))
    refs = collections.OrderedDict()
    for r in rows:
        k = work_key(r)
        if k not in refs:
            refs[k] = {"n": len(refs) + 1, "citation": r["Citation"], "pmid": r["PMID"], "doi": r["DOI"], "found_in": r["Found in"]}
    inv = collections.OrderedDict()
    for r in rows:
        k = (r["Category"], r["Interferent"].lower())
        e = inv.setdefault(k, {"interferent": r["Interferent"], "category": r["Category"], "phase": [], "directions": [], "methods": [], "refs": []})
        for field, value in (("phase", r["Testing phase"]), ("directions", r["Direction of effect"]), ("methods", r["Affected method/platform"])):
            if value and value not in e[field] and not (field == "methods" and value.lower() == "not reported"):
                e[field].append(value)
        n = refs[work_key(r)]["n"]
        if n not in e["refs"]:
            e["refs"].append(n)
    inventory = []
    for e in inv.values():
        e["directions"].sort(key=lambda v: DIRECTION_ORDER.index(v) if v in DIRECTION_ORDER else 99)
        inventory.append({"interferent": e["interferent"], "category": e["category"], "phase": ", ".join(e["phase"]),
                          "directions": ", ".join(e["directions"]) or "not reported", "methods": "; ".join(e["methods"]) or "not reported",
                          "sources": len(e["refs"]), "refs": e["refs"]})
    evidence = [dict(r, ref=refs[work_key(r)]["n"]) for r in rows]
    return inventory, evidence, list(refs.values())


QUICK_CORE = ["END-HEMOLYSIS", "END-ICTERUS", "END-LIPEMIA", "END-PROTEIN", "END-ANTIBODY", "END-METABOLITE", "EXO-DRUG",
              "EXO-BIOLOGIC", "EXO-SUPPLEMENT", "ANA-SPECIFICITY", "ANA-METHOD", "PRE-STORAGE", "PRE-TUBE"]


def quick_core(skill):
    """The categories a fast search must cover: read from the skill's own gate, so the two agree."""
    try:
        m = re.search(r"QUICK_CORE\s*=\s*\[(.*?)\]", open(os.path.join(skill, "scripts", "coverage_check.py"), encoding="utf-8").read(), re.S)
        found = re.findall(r"\"([A-Z]{3,4}-[A-Z]+)\"", m.group(1)) if m else []
        return found or QUICK_CORE
    except OSError:
        return QUICK_CORE


def completion(d, mode, state, rows, gates, skill):
    """How far the search is, counted in the steps the skill requires for its mode. The figure
    is a count of finished steps, not a forecast of time: in a deep search every new interferent
    adds a step, so the percentage can go down for a while."""
    log = _json(os.path.join(d, "search_log.json"))
    log = log if isinstance(log, dict) else {}
    queries = [q for q in (log.get("queries") if isinstance(log.get("queries"), list) else []) if isinstance(q, dict)]
    cats = list(category_order(skill))
    if mode == "quick":
        core = quick_core(skill)
        cats = [c for c in cats if c.startswith("GEN-") or c in core]
    na = log.get("not_applicable") if isinstance(log.get("not_applicable"), dict) else {}
    cats = [c for c in cats if c not in na or c.startswith("GEN-")]
    cat_db, int_db = collections.defaultdict(set), collections.defaultdict(set)
    for q in queries:
        db = str(q.get("db") or "").lower()
        cat_db[str(q.get("category"))].add(db)             # the log is written by the session: never trust its types
        if q.get("interferent"):
            int_db[str(q["interferent"]).lower()].add(db)
    need = {"pubmed", "crossref"}
    cat_done = sum(1 for c in cats if need <= cat_db[c])
    names = [str(i).strip().lower() for i in (log.get("interferents") if isinstance(log.get("interferents"), (list, dict)) else [])]
    rounds = [q.get("round") for q in queries if isinstance(q.get("round"), int)]
    steps = [{"label": "Categories searched in both databases", "done": cat_done, "total": len(cats), "weight": 40}]
    if mode == "deep":
        steps.append({"label": "Interferents with their own search in both databases", "done": sum(1 for i in names if need <= int_db[i]), "total": len(names), "weight": 30})
    else:
        steps.append({"label": "Confirming round", "done": 1 if rounds and max(rounds) >= 2 else 0, "total": 1, "weight": 30})
    steps += [{"label": "Evidence table written", "done": 1 if rows else 0, "total": 1, "weight": 15},
              {"label": "Checks of the skill passed", "done": sum(1 for k in ("coverage", "table") if gates.get(k, {}).get("ok")), "total": 2, "weight": 5},
              {"label": "Report written", "done": 1 if os.path.exists(os.path.join(d, "report.md")) else 0, "total": 1, "weight": 10}]
    percent = sum(s["weight"] * (s["done"] / s["total"] if s["total"] else 0) for s in steps)
    if mode == "deep" and not names:
        percent = min(percent, 40 * (cat_done / len(cats)) if cats else 0)      # nothing is known yet about the second half
    percent = 100 if state == "done" else min(99, round(percent))
    return {"percent": percent, "steps": [{k: s[k] for k in ("label", "done", "total")} for s in steps]}


_checks = {}


def checks(d, mode, skill):
    """The skill's own two gates, run on what the session left: was the search complete, and is
    every row of the table well formed and tied to a record that was actually retrieved?"""
    if not skill:
        return {}
    files = ["search_log.json", "evidence.csv", "merged.json"]
    stamp = (skill, mode, tuple(os.path.getmtime(os.path.join(d, f)) if os.path.exists(os.path.join(d, f)) else 0 for f in files))
    if _checks.get(d, (None,))[0] == stamp:
        return _checks[d][1]
    out = {}

    def run(key, script, args):
        try:
            r = subprocess.run([sys.executable, os.path.join(skill, "scripts", script), *args], cwd=d, capture_output=True, text=True, timeout=60)
            out[key] = {"ok": r.returncode == 0, "text": (r.stdout + r.stderr).strip()[-4000:]}
        except (OSError, subprocess.TimeoutExpired) as e:
            out[key] = {"ok": False, "text": f"The check could not run: {e}"}

    if os.path.exists(os.path.join(d, "search_log.json")):
        run("coverage", "coverage_check.py", ["search_log.json", "--mode", mode])
    if os.path.exists(os.path.join(d, "evidence.csv")):
        run("table", "validate_table.py", ["evidence.csv"] + (["--candidates", "merged.json"] if os.path.exists(os.path.join(d, "merged.json")) else []))
    _checks[d] = (stamp, out)
    return out


def summary(d):
    st = load_session(d)
    last = st["attempts"][-1]
    _, result = read_stream(last["log"])
    rows, _ = evidence_rows(d)
    if st["running"]:
        state = "running"
    elif st.get("stopped"):
        state = "stopped"
    elif result and result["ok"] and rows:
        state = "done"
    elif result and not result["ok"]:
        state = "failed"
    else:
        state = "ended"
    return st, {"id": st["id"], "analyte": st["analyte"], "mode": st["mode"], "mode_label": MODES.get(st["mode"], st["mode"]),
                "model": st.get("model") or "default", "effort": st.get("effort") or "default", "created": st["created"], "started": last["started"], "attempts": len(st["attempts"]),
                "state": state, "rows": len(rows), "interferents": len({(r["Category"], r["Interferent"].lower()) for r in rows})}


def view(rid, claude, servers):
    """What the Literature screening section shows: readiness, every search, and one in detail."""
    out = {"ready": ready(claude, servers), "runs": [], "run": None, "modes": MODES, "quota": quota()}
    for f in sorted(glob.glob(os.path.join(DIR, "*", "session.json")), reverse=True):
        try:
            out["runs"].append(summary(os.path.dirname(f))[1])
        except (OSError, ValueError, KeyError, IndexError):
            continue
    if not out["runs"]:
        return out
    running = next((r for r in out["runs"] if r["state"] == "running"), None)
    chosen = next((r for r in out["runs"] if r["id"] == rid), None) or running or out["runs"][0]
    d = os.path.join(DIR, chosen["id"])
    st = load_session(d)
    lines, result = [], None
    for i, a in enumerate(st["attempts"]):
        part, result = read_stream(a["log"])
        if i:
            lines.append(f"— continued {a['started'].replace('T', ' ')[:16]} —")
        lines += part
    rows, problem = evidence_rows(d)
    inventory, _, refs = tables(rows, out["ready"]["skill"])
    handed = handoffs(d)
    for e in inventory:
        e["handoff"] = handed.get(e["interferent"].lower())
    gates = {} if chosen["state"] == "running" else checks(d, st["mode"], out["ready"]["skill"])
    detail = dict(chosen, notes=st.get("notes", ""), folder=d, lines=lines[-400:], result=result, progress=progress(d), problem=problem,
                  inventory=inventory, references=len(refs), report=os.path.exists(os.path.join(d, "report.md")), checks=gates,
                  completion=completion(d, st["mode"], chosen["state"], rows, gates, out["ready"]["skill"]))
    out["run"] = detail
    out["quota"] = quota()
    return out


# ----------------------------------------------------------------------------- hand-over to Research
# The list of a search is only a list: each interferent is then researched on its own in the
# Research section, and only those results go into the database. What was handed over is noted
# in the search's folder, so the list can show it.
def handoffs(d):
    try:
        data = json.load(open(os.path.join(d, "handoffs.json"), encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def note_handoff(rid, name, analyte, interferent):
    """Remember that a research was started for one interferent of this search."""
    try:
        d = run_dir(rid)
    except Problem:
        return                                           # the search was deleted meanwhile; the research goes on
    data = handoffs(d)
    data[str(name).strip().lower()] = {"analyte": analyte, "interferent": interferent,
                                       "at": datetime.datetime.now().astimezone().isoformat(timespec="minutes")}
    tmp = os.path.join(d, "handoffs.json.tmp")
    json.dump(data, open(tmp, "w", encoding="utf-8"), indent=1)
    os.replace(tmp, os.path.join(d, "handoffs.json"))


# ----------------------------------------------------------------------------- starting and stopping
def prompt(st, d, skill, resumed):
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    text = f"""Use the skill "{SKILL_NAME}". Its files are in "{skill}": read "{skill}/SKILL.md" first, then
the reference files it names (in "{skill}/references"), and follow the skill exactly.

analyte: {st['analyte']}
mode: {st['mode']}{' (the skill calls the fast search "quick")' if st['mode'] == 'quick' else ''}
"""
    if st.get("notes"):
        text += f"note from the user about the analyte or the scope: {st['notes']}\n"
    text += f"""
Environment note from the program that started this session (the EFLM Database Manager): you are
running unattended, directly on the user's Mac in Claude Code.
- Your working directory "{d}" is the run folder of this search. Write the working files there
  under exactly these names: search_log.json, candidates.json, merged.json, evidence.csv,
  report.md. The program reads search_log.json and evidence.csv while you work to show the
  progress, so rewrite each of them completely and validly after every round of searching.
- Run the skill's scripts as plain commands, for example:
  python3 "{skill}/scripts/merge_candidates.py" candidates.json --out merged.json
  python3 "{skill}/scripts/coverage_check.py" search_log.json --mode {st['mode']}
  python3 "{skill}/scripts/validate_table.py" evidence.csv --candidates merged.json
  python3 "{skill}/scripts/build_report.py" evidence.csv --analyte "{st['analyte']}" --out report.md
- The search tools are mcp__pubmed-search__pubmed_search (query, max_results up to 100, sort),
  mcp__pubmed-search__pubmed_get_article (one PMID: metadata and abstract),
  mcp__crossref-search__crossref_search and mcp__crossref-search__crossref_get_work. This is the
  simpler PubMed server the skill mentions: it has no paging offset, no batch metadata, no
  related-articles, id-conversion, citation-lookup or full-text tool. When a PubMed query has
  more results than one call returns, split it (narrower terms or publication-date ranges) and
  log each piece. Skip the steps that need the missing tools and name them under Limitations.
- Only these shell commands are available: python3, sleep, ls, cat, head, tail, grep, wc, find,
  mkdir, cp, date, echo. There is no web access other than the PubMed and Crossref tools.
- Nobody is watching. Ask no questions. If the analyte is ambiguous, take its most common meaning
  in the clinical laboratory and say which one you took in the first line of the report. If the
  PubMed or the Crossref tools keep failing, write what happened into report.md, say it in your
  final message, and stop.
- Write report.md and every free-text cell of evidence.csv in English. report.md must hold all
  parts of the skill's Output section around the generated tables.
- The current time is {now}.
"""
    if resumed:
        text += """- This run folder already holds working files of an earlier session for the same analyte
  (stopped, interrupted, or a finished fast search). Load them, do not repeat the queries that
  search_log.json already lists, and continue from where they stop until the skill's gates pass
  for the mode given above.
"""
    return text


def slug(text):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")[:40] or "analyte"


def start(p, claude, servers, sandbox=True):
    """Start a new search, or continue an existing one (p['continue'] = its id). Returns the id."""
    skill = skill_dir()
    if not skill:
        raise Problem("The skill is not installed on this Mac.")
    os.makedirs(DIR, exist_ok=True)
    now = datetime.datetime.now()
    model = str(p.get("model") or "").strip()
    effort = str(p.get("effort") or "").strip()
    effort = effort if effort in EFFORTS else ""
    if p.get("continue"):
        d = run_dir(p["continue"])
        st = load_session(d)
        if st["running"]:
            raise Problem("This search is still running.")
        if p.get("mode") in MODES:
            st["mode"] = p["mode"]
        st["model"] = model
        st["effort"] = effort
        st["stopped"] = False
        resumed = True
    else:
        rid = f"{now:%Y%m%d-%H%M%S}_{slug(p['analyte'])}"
        d, n = os.path.join(DIR, rid), 1
        while os.path.exists(d):                       # two searches started within the same second
            n += 1
            d = os.path.join(DIR, f"{rid}-{n}")
        rid = os.path.basename(d)
        os.makedirs(d)
        st = {"id": rid, "analyte": p["analyte"].strip(), "mode": p["mode"], "model": model, "effort": effort, "notes": str(p.get("notes") or "").strip(),
              "created": now.astimezone().isoformat(timespec="seconds"), "attempts": []}
        resumed = False
    mcp = os.path.join(d, "mcp.json")
    json.dump({"mcpServers": servers}, open(mcp, "w", encoding="utf-8"))
    os.chmod(mcp, 0o600)                               # the server definitions may hold keys
    log_path = os.path.join(d, f"session-{len(st['attempts']) + 1}.jsonl")
    cmd = [claude, "-p", prompt(st, d, skill, resumed), "--output-format", "stream-json", "--verbose",
           "--mcp-config", mcp, "--strict-mcp-config", "--add-dir", skill, "--allowed-tools", *TOOLS, edit_rule(d)]
    if model:
        cmd += ["--model", model]
    if effort:
        cmd += ["--effort", effort]
    if sandbox:                                        # the search writes only into its own folder
        # the skill's folder is given to the session for reading; it is closed for writing, because
        # the manager itself runs the skill's two check scripts afterwards, outside any sandbox
        cmd += ["--settings", json.dumps(sandbox_settings(protected=[skill], unreadable=[mcp]))]
    env = dict(os.environ)
    env["PATH"] = ":".join(["/opt/homebrew/bin", "/usr/local/bin", os.path.dirname(sys.executable), env.get("PATH", "")])
    proc = subprocess.Popen(cmd, cwd=d, stdin=subprocess.DEVNULL, stdout=open(log_path, "w", encoding="utf-8"),
                            stderr=subprocess.STDOUT, env=env, start_new_session=True)     # outlives the manager
    SPAWNED.add(proc.pid)
    st["attempts"].append({"started": now.astimezone().isoformat(timespec="seconds"), "pid": proc.pid, "pstart": proc_started(proc.pid), "log": log_path,
                           "mode": st["mode"], "model": model, "effort": effort})
    save_session(d, st)
    return st["id"]


def running():
    for f in glob.glob(os.path.join(DIR, "*", "session.json")):
        try:
            st = load_session(os.path.dirname(f))
        except (OSError, ValueError, KeyError):
            continue
        if st["running"]:
            return st
    return None


def stop(rid):
    d = run_dir(rid)
    st = load_session(d)
    if st["running"]:
        last = st["attempts"][-1]
        if not end_process(last["pid"], last.get("pstart", "")):
            raise Problem("The session did not stop. Try again in a moment.")
        st["stopped"] = True
        save_session(d, st)


def delete(rid):
    """Move the folder of a search to the Trash (it stays there until the Trash is emptied)."""
    d = run_dir(rid)
    if load_session(d)["running"]:
        raise Problem("Stop the search before deleting it.")
    trash = os.environ.get("MANAGER_TRASH") or os.path.expanduser("~/.Trash")
    os.makedirs(trash, exist_ok=True)
    target = os.path.join(trash, f"interference-search_{rid}")
    n = 1
    while os.path.exists(target):
        n += 1
        target = os.path.join(trash, f"interference-search_{rid}_{n}")
    shutil.move(d, target)
    _checks.pop(d, None)
    return target


# ----------------------------------------------------------------------------- files to download
def _xml_text(v):
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]", "", "" if v is None else str(v)))


def _col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def write_xlsx(path, sheets):
    """A plain Excel workbook. sheets = [(name, header, rows, widths)]; numbers stay numbers,
    everything else is text; the header row is bold, frozen and filterable."""
    def sheet_xml(header, rows, widths):
        out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
               '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>',
               "<cols>" + "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths)) + "</cols>", "<sheetData>"]
        for ri, row in enumerate([header] + rows):
            cells = []
            for ci, v in enumerate(row):
                ref = f"{_col(ci)}{ri + 1}"
                style = 1 if ri == 0 else 2
                if isinstance(v, (int, float)) and not isinstance(v, bool) and ri:
                    cells.append(f'<c r="{ref}" s="{style}"><v>{v}</v></c>')
                else:
                    cells.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{_xml_text(v)}</t></is></c>')
            out.append(f'<row r="{ri + 1}">{"".join(cells)}</row>')
        out.append("</sheetData>")
        if rows and header:
            out.append(f'<autoFilter ref="A1:{_col(len(header) - 1)}{len(rows) + 1}"/>')
        out.append("</worksheet>")
        return "".join(out)

    names = []
    for name, *_ in sheets:
        name = re.sub(r"[\[\]:*?/\\]", " ", name)[:31]
        names.append(name)
    n = len(sheets)
    files = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(n)) + "</Types>",
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
        + "".join(f'<sheet name="{_xml_text(nm)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, nm in enumerate(names)) + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>' for i in range(n))
        + f'<Relationship Id="rId{n + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FFE8F1FD"/><bgColor indexed="64"/></patternFill></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
    }
    for i, (_, header, rows, widths) in enumerate(sheets):
        files[f"xl/worksheets/sheet{i + 1}.xml"] = sheet_xml(header, rows, widths)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)


INVENTORY_HEADER = ["Interferent", "Category", "Testing phase", "Direction(s) reported", "Methods/platforms affected", "No. of sources"]


def doi_url(doi):
    doi = (doi or "").strip()
    return f"https://doi.org/{doi}" if doi and doi.lower() != "none" else ""


def export(rid, kind):
    """Write one result file of a search into the Downloads folder; returns its path."""
    d = run_dir(rid)
    st = load_session(d)
    rows, problem = evidence_rows(d)
    if kind != "report" and not rows:
        raise Problem(problem or "This search has no evidence table yet.")
    skill = skill_dir()
    inventory, evidence, refs = tables(rows, skill)
    by_n = {r["n"]: r for r in refs}
    folder = os.environ.get("MANAGER_DOWNLOADS") or os.path.expanduser("~/Downloads")
    os.makedirs(folder, exist_ok=True)
    stem = f"{slug(st['analyte'])}_interferences_{'fast' if st['mode'] == 'quick' else 'deep'}_{st['created'][:10].replace('-', '')}"
    names = {"inventory_csv": f"{stem}_list.csv", "evidence_csv": f"{stem}_evidence.csv", "xlsx": f"{stem}.xlsx", "report": f"{stem}_report.md"}
    if kind not in names:
        raise Problem("unknown file type")
    base, ext = os.path.splitext(names[kind])
    path, n = os.path.join(folder, names[kind]), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{base} ({n}){ext}")

    if kind == "report":
        src = os.path.join(d, "report.md")
        if not os.path.exists(src):
            raise Problem("This search has not written its report yet.")
        shutil.copyfile(src, path)
    elif kind == "evidence_csv":
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:        # the signature lets Excel read the arrows
            w = csv.writer(fh)
            w.writerow(COLUMNS)
            w.writerows([r[c] for c in COLUMNS] for r in evidence)
    elif kind == "inventory_csv":
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(INVENTORY_HEADER + ["Citations", "PMIDs", "DOIs"])
            for e in inventory:
                rs = [by_n[i] for i in e["refs"]]
                w.writerow([e["interferent"], e["category"], e["phase"], e["directions"], e["methods"], e["sources"],
                            " || ".join(r["citation"] for r in rs), "; ".join(r["pmid"] for r in rs), "; ".join(r["doi"] for r in rs)])
    else:
        log = _json(os.path.join(d, "search_log.json")) or {}
        queries = [q for q in log.get("queries", []) if isinstance(q, dict)]
        ch = checks(d, st["mode"], skill)
        pr = progress(d)
        about = [["Analyte", st["analyte"]], ["Search", MODES.get(st["mode"], st["mode"])], ["Started", st["created"].replace("T", " ")[:16]],
                 ["Model", st.get("model") or "default of Claude Code"], ["Effort", EFFORTS.get(st.get("effort")) or "default of Claude Code"], ["Databases", "PubMed and Crossref (searched through their MCP servers)"],
                 ["PubMed queries", pr["pubmed"] if pr["pubmed"] is not None else "not recorded"],
                 ["Crossref queries", pr["crossref"] if pr["crossref"] is not None else "not recorded"],
                 ["Search rounds", pr["rounds"] if pr["rounds"] is not None else "not recorded"],
                 ["Unique works after merge", pr["works"] if pr["works"] is not None else "not recorded"],
                 ["Interferents in the list", len(inventory)], ["Evidence rows", len(evidence)], ["References", len(refs)],
                 ["Coverage check", ("passed" if ch["coverage"]["ok"] else "gaps remain; see the report") if "coverage" in ch else "not run"],
                 ["Table check", ("passed" if ch["table"]["ok"] else "errors found; see the report") if "table" in ch else "not run"],
                 ["Note", "Every row comes from a record retrieved from PubMed or Crossref in this search. No literature search can prove that nothing was missed."
                          + (" This was a fast search: not every category was searched and saturation was not checked." if st["mode"] == "quick" else "")],
                 ["Made with", f"the skill {SKILL_NAME}, started from the EFLM Database Manager"]]
        if st.get("notes"):
            about.insert(2, ["Note given for the search", st["notes"]])
        write_xlsx(path, [
            ("Interference list", INVENTORY_HEADER + ["References"],
             [[e["interferent"], e["category"], e["phase"], e["directions"], e["methods"], e["sources"], ", ".join(f"[{i}]" for i in e["refs"])] for e in inventory],
             [34, 18, 16, 18, 48, 12, 22]),
            ("Evidence", COLUMNS + ["Reference no."], [[r[c] for c in COLUMNS] + [r["ref"]] for r in evidence],
             [30, 18, 15, 36, 12, 34, 44, 18, 22, 60, 11, 26, 16, 20, 12]),
            ("References", ["No.", "Citation", "PMID", "DOI", "Link", "Found in"],
             [[r["n"], r["citation"], r["pmid"], r["doi"], doi_url(r["doi"]), r["found_in"]] for r in refs], [6, 90, 11, 30, 40, 16]),
            ("Search log", ["Query", "Round", "Database", "Category", "Interferent", "Query text", "Total", "Screened", "Relevant", "New interferents", "Note"],
             [[q.get("id", ""), q.get("round", ""), q.get("db", ""), q.get("category", ""), q.get("interferent") or "", q.get("query", ""),
               q.get("total") if q.get("total") is not None else "", q.get("screened") if q.get("screened") is not None else "",
               q.get("relevant") if q.get("relevant") is not None else "", ", ".join(map(str, q.get("new_interferents") or [])),
               " ".join(str(q.get(k)) for k in ("note", "stopped") if q.get(k))] for q in queries],
             [8, 7, 10, 18, 22, 70, 8, 9, 9, 34, 40]),
            ("About", ["Item", "Value"], about, [28, 100]),
        ])
    return path
