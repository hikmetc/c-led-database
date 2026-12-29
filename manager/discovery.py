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
import skill_rules as SKR
from xml.sax.saxutils import escape

CONFIG_DIR = os.environ.get("MANAGER_CONFIG_DIR") or os.path.expanduser("~/Library/Application Support/EFLM-LED-Manager")
DIR = os.path.join(CONFIG_DIR, "discovery")
SKILL_NAME = "laboratory-interference-discovery"
MODES = {"quick": "Fast search", "deep": "Deep search"}
EFFORTS = {"low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra high", "max": "Maximum"}   # Claude Code --effort / Gemini thinking
GEMINI_THINKING = {
    "low": {"level": "LOW", "level4": "LOW", "budget": 1024},
    "medium": {"level": "MEDIUM", "level4": "MEDIUM", "budget": 8192},
    "high": {"level": "HIGH", "level4": "HIGH", "budget": 24576},
    "xhigh": {"level": "HIGH", "level4": "XHIGH", "budget": 32768},
    "max": {"level": "HIGH", "level4": "XHIGH", "budget": 32768},
}


def provider_of(model):
    """Return 'gemini' for Gemini model ids, otherwise 'claude'."""
    return "gemini" if str(model or "").strip().lower().startswith("gemini-") else "claude"


def agy_binary():
    """Find the Antigravity CLI (`agy`) on this Mac, or None when not installed."""
    override = os.environ.get("MANAGER_AGY")
    if override:
        return override if os.path.exists(override) else None
    found = shutil.which("agy")
    if found:
        return found
    for p in (os.path.expanduser("~/.local/bin/agy"), "/opt/homebrew/bin/agy", "/usr/local/bin/agy"):
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def gemini_binary():
    """Find the Gemini CLI (`gemini`) on this Mac, or None when not installed."""
    override = os.environ.get("MANAGER_GEMINI")
    if override:
        return override if os.path.exists(override) else None
    found = shutil.which("gemini")
    if found:
        return found
    for p in ("/opt/homebrew/bin/gemini", "/usr/local/bin/gemini",
              os.path.expanduser("~/.npm-global/bin/gemini"), os.path.expanduser("~/.local/bin/gemini")):
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


# The older models that only the separate Gemini CLI runs. Every other Gemini model is run by
# Antigravity CLI, which lists its own models (agy_models).
GEMINI_CLI_MODELS = [
    {"id": "gemini-3-pro-preview", "label": "Gemini 3 Pro (Preview)"},
    {"id": "gemini-3-flash-preview", "label": "Gemini 3 Flash (Preview)"},
    {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro"},
    {"id": "gemini-2.5-flash", "label": "Gemini 2.5 Flash"},
]
# what is assumed when Antigravity CLI cannot be asked for its models (not installed, offline)
AGY_FALLBACK = {"gemini-4-neon": {"label": "Gemini Neon", "efforts": ["low", "medium", "high", "xhigh"]},
                "gemini-4-hydrogen": {"label": "Gemini Hydrogen", "efforts": ["low", "medium", "high", "xhigh"]},
                "gemini-4-carbon": {"label": "Gemini Carbon", "efforts": ["low", "medium", "high"]}}
AGY_EFFORTS = ["low", "medium", "high", "xhigh"]
AGY_MODELS_CACHE = os.path.join(CONFIG_DIR, "agy_models.json")


def gemini_runtime(model):
    """Which Google CLI runs a Gemini model: 'gemini' (Gemini CLI) for the older models it alone
    runs, else 'agy' (Antigravity CLI, the Google AI Pro/Ultra subscription)."""
    m = str(model or "").strip().lower()
    return "gemini" if m in {x["id"] for x in GEMINI_CLI_MODELS} else "agy"


def parse_agy_models(text):
    """`agy models` prints one "slug<TAB>label" line per model and effort ("gemini-4-neon-high
    Gemini Neon (High)"). Returns {base id: {"label", "efforts"}} for the Gemini models; the
    orchestrators and the other vendors' models it also lists are left out."""
    out = {}
    for line in (text or "").splitlines():
        parts = line.strip().split(None, 1)
        if not parts or not parts[0].startswith("gemini-") or "orchestrator" in parts[0]:
            continue
        m = re.fullmatch(r"(gemini-[a-z0-9.\-]+?)(?:-(low|medium|high|xhigh))?", parts[0])
        if not m:
            continue
        label = re.sub(r"\s*\([^)]*\)\s*$", "", parts[1] if len(parts) > 1 else m.group(1)).strip()
        entry = out.setdefault(m.group(1), {"label": label or m.group(1), "efforts": []})
        if m.group(2) and m.group(2) not in entry["efforts"]:
            entry["efforts"].append(m.group(2))
    for e in out.values():
        e["efforts"].sort(key=AGY_EFFORTS.index)
    return out


def agy_models(agy=None, refresh=False):
    """The Gemini models this Antigravity CLI offers, as parse_agy_models gives them; asked from
    the program itself (cached until the program changes), so that the list follows its updates.
    None when it cannot be asked."""
    ag = agy or agy_binary()
    if not ag:
        return None
    try:
        stamp = f"{os.path.realpath(ag)}:{os.path.getmtime(os.path.realpath(ag))}"
    except OSError:
        return None
    try:
        cache = json.load(open(AGY_MODELS_CACHE, encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    if cache.get("stamp") == stamp and cache.get("models") and not refresh:
        return cache["models"]
    try:
        r = subprocess.run([ag, "models"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                           env=subscription_only_env(os.environ))
        models = parse_agy_models(r.stdout)
    except (OSError, subprocess.SubprocessError):
        models = {}
    if not models:
        return cache.get("models")                 # the last known list rather than nothing
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        json.dump({"stamp": stamp, "models": models}, open(AGY_MODELS_CACHE, "w", encoding="utf-8"))
    except OSError:
        pass
    return models


def agy_model_slug(model, effort="", models=None):
    """The exact Antigravity CLI model id for a model and an effort level: Antigravity names one
    model per effort ("gemini-4-neon-high"). The effort asked for is taken when the model has it,
    else the nearest lower one ("max" is "xhigh"); without an effort, "high"."""
    m = str(model or "").strip().lower()
    e = {"max": "xhigh"}.get(str(effort or "").strip().lower(), str(effort or "").strip().lower()) or "high"
    if re.search(r"-(?:low|medium|high|xhigh)$", m):
        return m
    known = models if models is not None else (agy_models() or {})
    efforts = (known.get(m) or AGY_FALLBACK.get(m) or {}).get("efforts")
    if not efforts:
        return m                                     # a model without effort variants
    want = AGY_EFFORTS.index(e) if e in AGY_EFFORTS else AGY_EFFORTS.index("high")
    lower = [x for x in efforts if AGY_EFFORTS.index(x) <= want]
    return f"{m}-{lower[-1] if lower else efforts[0]}"


def gemini_model_list(agy=None, ask=True):
    """The Gemini models to offer, and whether Antigravity CLI itself listed them: its own list
    (or a fallback when it cannot be asked, or ask is False), then the older models only Gemini
    CLI runs."""
    found = agy_models(agy) if ask and (agy or agy_binary()) else None
    agy_list = [{"id": k, "label": v["label"], "runtime": "agy", "efforts": v["efforts"]}
                for k, v in sorted((found or AGY_FALLBACK).items(), key=lambda kv: kv[0])]
    return agy_list + [dict(x, runtime="gemini") for x in GEMINI_CLI_MODELS], found is not None


def subscription_only_env(base_env):
    """Return a copy of base_env with paid API / Vertex / GCA variables stripped, so that a Google
    CLI (Antigravity or Gemini CLI) can ONLY use the user's Google sign-in and subscription quota
    (never pay-as-you-go API billing)."""
    env = dict(base_env)
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_GCA"):
        env.pop(k, None)
    return env


# ----------------------------------------------------------------------------- confining a Google CLI
# Antigravity CLI has a terminal sandbox of its own, but on a personal Google account it cannot be
# closed: a blocked command is simply run again outside it ("BypassSandbox"), and unattended
# sessions approve that by themselves. The whole session is therefore started inside the macOS
# sandbox (Seatbelt, the same mechanism Claude Code uses): the CLI, its tools, every command it
# runs and the search servers it starts can write only into the folders named here. The network
# stays open, because the model itself is reached over it.
TEMP_PLACES = ["/private/tmp", "/private/var/folders", "/dev"]
GOOGLE_CLI_STATE = {
    # where each CLI keeps its own state (conversations, logs, caches), and what in there it must
    # not change: its settings and its own programs
    "agy": (["~/.gemini/antigravity-cli", "~/Library/Caches"],
            ["~/.gemini/antigravity-cli/settings.json", "~/.gemini/antigravity-cli/bin", "~/.gemini/antigravity-cli/plugin_bin"]),
    "gemini": (["~/.gemini", "~/Library/Caches"],
               ["~/.gemini/settings.json", "~/.gemini/.env", "~/.gemini/GEMINI.md", "~/.gemini/antigravity-cli"]),
}
# Antigravity's own web tools are switched off: a session reaches the literature only through the
# PubMed and Crossref servers, as a Claude session does.
AGY_SESSION_SETTINGS = {"permissions": {"deny": ["read_url(*)", "execute_url(*)"]}}


def _sb_path(p):
    real = os.path.realpath(os.path.expanduser(p))
    return '"' + real.replace("\\", "\\\\").replace('"', '\\"') + '"'


def seatbelt_profile(writable, protected=(), unreadable=(), only_run=None):
    """A macOS sandbox profile: everything is allowed except writing outside `writable` (and the
    temporary folders), writing into `protected`, and reading `unreadable` and the usual places of
    keys, tokens and browser sign-ins (SECRET_PLACES, except the keychain)."""
    allowed = " ".join(f"(subpath {_sb_path(p)})" for p in list(writable) + TEMP_PLACES)
    rules = ["(version 1)", "(allow default)", f"(deny file-write* (require-not (require-any {allowed})))"]
    if protected:
        rules.append("(deny file-write* " + " ".join(f"(subpath {_sb_path(p)})" for p in protected) + ")")
    if only_run:                                    # (archive, run folder): the other runs of the archive are closed for writing
        archive, run = (os.path.realpath(os.path.expanduser(p)) for p in only_run)
        topics = "^" + re.sub(r"([^A-Za-z0-9/_ -])", r"\\\1", archive) + "/[^/]+__[^/]+(/|$)"
        rules.append(f'(deny file-write* (require-all (regex #"{topics}") (require-not (subpath {_sb_path(run)}))))')
    # the keychain stays readable: the CLI keeps its Google sign-in there, and its files are
    # encrypted and opened through the system's own service, not read as plain files
    secrets = [p for p in SECRET_PLACES if p != "~/Library/Keychains"]
    rules.append("(deny file-read* " + " ".join(f"(subpath {_sb_path(p)})" for p in list(unreadable) + secrets) + ")")
    return "\n".join(rules)


def google_cli_command(cmd, runtime, writable, protected=(), sandbox=True, only_run=None):
    """The command line of a Gemini session: the CLI's own command, started inside the macOS
    sandbox unless the sandbox is switched off in the settings."""
    if not sandbox:
        return cmd
    if not os.path.exists("/usr/bin/sandbox-exec"):
        raise Problem("The macOS sandbox (sandbox-exec) is not available on this Mac, so a Gemini session cannot be confined. "
                      "Use a Claude model, or switch the sandbox off in config.json (\"sandbox\": false) if you accept that.")
    state, closed = GOOGLE_CLI_STATE[runtime]
    return ["/usr/bin/sandbox-exec", "-p", seatbelt_profile(list(writable) + state, list(protected) + closed, only_run=only_run)] + cmd


def agy_command(ag, prompt_text, model, effort, writable, protected=(), sandbox=True, only_run=None):
    """An unattended Antigravity CLI session. --no-server keeps the tools in this process (a
    shared server started elsewhere would run them outside the sandbox). Permissions are
    approved without asking: nobody is there to answer, and the sandbox is what bounds them."""
    cmd = [ag, "--no-server", "-p", prompt_text, "--model", agy_model_slug(model, effort), "--output-format", "stream-json",
           "--dangerously-skip-permissions", "--settings", json.dumps(AGY_SESSION_SETTINGS)]
    return google_cli_command(cmd, "agy", writable, protected, sandbox, only_run)


def write_agy_mcp_config(workspace_dir, servers):
    """Write workspace-scoped MCP servers to <workspace>/.agents/mcp_config.json for Antigravity CLI."""
    path = os.path.join(workspace_dir, ".agents", "mcp_config.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"                # replaced in one step: another session may be reading it
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"mcpServers": dict(servers or {})}, fh, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    return path


def write_gemini_settings(path, servers, model="", effort=""):
    """Write a Gemini CLI settings.json with MCP servers and thinking effort configuration."""
    cfg = {
        "mcpServers": dict(servers or {}),
        "mcp": {"allowed": sorted((servers or {}).keys())},
    }
    if model and effort in GEMINI_THINKING:
        t = GEMINI_THINKING[effort]
        # Gemini 4.x supports thinkingLevel up to XHIGH; Gemini 3.x uses thinkingLevel up to HIGH; Gemini 2.5 uses thinkingBudget
        if re.match(r"^gemini-4", model, re.I):
            thinking = {"thinkingLevel": t["level4"]}
        elif re.match(r"^gemini-3", model, re.I):
            thinking = {"thinkingLevel": t["level"]}
        else:
            thinking = {"thinkingBudget": t["budget"]}
        cfg["modelConfigs"] = {
            "overrides": [{"match": {"model": model}, "modelConfig": {"generateContentConfig": {"thinkingConfig": thinking}}}]
        }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
    os.chmod(path, 0o600)
    return path
COLUMNS = ["Interferent", "Category", "Testing phase", "Mechanism", "Direction of effect", "Affected method/platform",
           "Reported effect", "Sample type", "Evidence type", "Citation", "PMID", "DOI", "Found in", "Data source"]
RUN_ID = re.compile(r"\d{8}-\d{6}_[a-z0-9-]+")
# what the unattended session may use: files, the two search servers and a list of shell commands
# the skill's scripts need. This is a list of tools, not a sandbox: python3 can run any code.
TOOLS = ["Read", "Glob", "Grep", "Skill", "Agent", "Task", "TodoWrite",          # writing is granted per folder, see edit_rule()
         "mcp__led-pubmed__pubmed_search", "mcp__led-pubmed__pubmed_get_article", "mcp__led-pubmed__pubmed_related",
         "mcp__led-crossref__crossref_search", "mcp__led-crossref__crossref_get_work"] + [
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


def ready(claude, servers, gemini=None, agy=None):
    skill = skill_dir()
    gem = gemini_binary() if gemini is None else gemini
    ag = agy_binary() if agy is None else agy
    return {"claude": bool(claude), "gemini": bool(gem), "agy": bool(ag), "pubmed": "led-pubmed" in servers, "crossref": "led-crossref" in servers,
            "skill": skill, "ok": bool(claude or gem or ag) and "led-pubmed" in servers and "led-crossref" in servers and bool(skill)}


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
AGY_QUOTA = os.path.join(CONFIG_DIR, "agy_quota.json")
WINDOWS = [("five_hour", "5-hour window"), ("seven_day", "7-day window")]
_quota = {}
_agy_quota = {}
_agy_quota_checked_at = 0.0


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
            pct = round(w["utilization"] * 100)
            windows.append({"key": key, "label": label, "percent": pct, "remaining": max(0, 100 - pct),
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


def _finalize_quota(raw):
    out = json.loads(json.dumps(raw))
    now = datetime.datetime.now().astimezone()
    try:
        at = datetime.datetime.fromisoformat(out["at"].replace("Z", "+00:00")).astimezone()
        out["at"] = at.isoformat(timespec="minutes")
        out["minutes_ago"] = max(0, round((now - at).total_seconds() / 60))
    except (ValueError, KeyError, AttributeError):
        out["minutes_ago"] = None
    for w in out.get("windows", []):
        if "remaining" not in w and isinstance(w.get("percent"), (int, float)):
            w["remaining"] = max(0, min(100, 100 - round(w["percent"])))
        try:
            resets = w.get("resets")
            w["reset_passed"] = bool(resets) and datetime.datetime.fromisoformat(str(resets).replace("Z", "+00:00")) <= now
        except ValueError:
            w["reset_passed"] = False
    return out


def quota():
    """The last usage report: [{label, percent, remaining, resets}], when it was made, and a window that
    has reset since then is shown as such instead of with its old figure."""
    with _lock:
        if not _quota:
            try:
                _quota.update(json.load(open(QUOTA, encoding="utf-8")))
            except (OSError, ValueError):
                return None
        return _finalize_quota(_quota)


def _norm_reset(val):
    """Normalize a reset timestamp (epoch seconds/ms, ISO string, or relative text) to local ISO or readable text."""
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        ts = val / 1000.0 if val > 1e12 else float(val)
        if ts > 1e9:
            return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="minutes")
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.isoformat(timespec="minutes")
    except ValueError:
        return s


def _pct_from_value(val, is_fraction_hint=False):
    """Parse a percentage (0-100) or fraction (0.0-1.0) from a number or string like '82%'."""
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, str):
        m = re.search(r"(\d+(?:\.\d+)?)\s*%?", val)
        if not m:
            return None
        num = float(m.group(1))
        has_pct = "%" in val
        if not has_pct and (is_fraction_hint or (0.0 < num < 1.0)):
            num *= 100.0
        return max(0, min(100, round(num)))
    if isinstance(val, (int, float)):
        num = float(val)
        if is_fraction_hint and num <= 1.0:
            num *= 100.0
        elif isinstance(val, float) and 0.0 < num < 1.0:
            num *= 100.0
        return max(0, min(100, round(num)))
    return None


def _window_key(text):
    """Classify a window name into ('five_hour', '5-hour window') or ('seven_day', 'Weekly (7-day) window'), else None."""
    t = str(text or "").strip().lower()
    if not t:
        return None
    if re.search(r"\b(?:5\s*[-]?\s*h(?:our|r)?s?|five[\s_-]*hour|hourly|short[\s_-]*term|rolling|session)\b", t):
        return ("five_hour", "5-hour window")
    if re.search(r"\b(?:7\s*[-]?\s*d(?:ay)?s?|seven[\s_-]*day|week(?:ly)?)\b", t):
        return ("seven_day", "Weekly (7-day) window")
    return None


def _is_non_gemini_group(text):
    t = str(text or "").strip().lower()
    if not t or "gemini" in t:
        return False
    return bool(re.search(r"\b(?:claude|gpt|openai|anthropic|o3|o4|sonnet|opus|haiku)\b", t))


def parse_agy_usage(raw_text):
    """Parse `agy usage --json` or plain-text `agy usage` output into normalized Gemini 5-hour and weekly windows.
    Prioritizes the Gemini model group and ignores Claude/GPT third-party pools when Gemini entries are present."""
    text = str(raw_text or "").strip()
    if not text:
        return None
    now_iso = datetime.datetime.now().astimezone().isoformat(timespec="minutes")
    found = {}  # key -> (priority, window_dict); priority 2 = explicit gemini group, 1 = neutral/unspecified

    def record(key, label, used_pct, resets, priority):
        if used_pct is None:
            return
        used = max(0, min(100, int(used_pct)))
        rem = max(0, min(100, 100 - used))
        prev = found.get(key)
        if prev is None or priority > prev[0]:
            found[key] = (priority, {"key": key, "label": label, "percent": used, "remaining": rem, "resets": _norm_reset(resets)})

    def extract_pct_and_reset(obj):
        used_pct = None
        rem_pct = None
        resets = None
        for k, v in obj.items():
            kl = str(k).lower()
            if resets is None and any(tok in kl for tok in ("reset", "refresh", "renew")):
                resets = v
            if isinstance(v, (dict, list)):
                continue
            if any(tok in kl for tok in ("remain", "left", "avail")):
                frac_hint = "fraction" in kl or "ratio" in kl
                p = _pct_from_value(v, is_fraction_hint=frac_hint)
                if p is not None:
                    rem_pct = p
            elif any(tok in kl for tok in ("used", "util", "consum", "spent")):
                frac_hint = "util" in kl or "fraction" in kl or "ratio" in kl
                p = _pct_from_value(v, is_fraction_hint=frac_hint)
                if p is not None:
                    used_pct = p
        if used_pct is None and rem_pct is not None:
            used_pct = max(0, min(100, 100 - rem_pct))
        return used_pct, resets

    # 1) Try JSON first (agy usage --json or stream-json)
    parsed_json = None
    try:
        parsed_json = json.loads(text)
    except ValueError:
        for line in reversed(text.splitlines()):
            line = line.strip()
            if line.startswith(("{", "[")):
                try:
                    parsed_json = json.loads(line)
                    break
                except ValueError:
                    pass

    if parsed_json is not None:
        def walk(node, group_ctx="", win_ctx=""):
            if isinstance(node, list):
                for item in node:
                    walk(item, group_ctx, win_ctx)
                return
            if not isinstance(node, dict):
                return
            g_parts = [group_ctx]
            for gk in ("group", "model_group", "modelGroup", "pool", "name", "model", "title", "category", "provider"):
                if isinstance(node.get(gk), str) and node.get(gk).strip():
                    g_parts.append(node[gk].strip())
            cur_group = " ".join(p for p in g_parts if p)
            if _is_non_gemini_group(cur_group):
                return
            prio = 2 if "gemini" in cur_group.lower() else 1

            w_hint = win_ctx
            for wk in ("window", "limit", "limit_type", "limitType", "period", "interval", "key", "label", "type", "name"):
                if isinstance(node.get(wk), str):
                    hit = _window_key(node[wk])
                    if hit:
                        w_hint = hit
                        break
            used_pct, resets = extract_pct_and_reset(node)
            if used_pct is not None and isinstance(w_hint, tuple):
                record(w_hint[0], w_hint[1], used_pct, resets, prio)

            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    if _is_non_gemini_group(k):
                        continue
                    sub_win = _window_key(k) or w_hint
                    sub_group = f"{cur_group} {k}".strip() if "gemini" in str(k).lower() else cur_group
                    walk(v, sub_group, sub_win)

        walk(parsed_json)

    # 2) Fallback: plain text table/lines from `agy usage`
    if not found:
        cur_group = ""
        for raw_line in text.splitlines():
            line = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw_line).strip()
            if not line:
                continue
            low = line.lower()
            if "gemini" in low:
                cur_group = "gemini"
            elif _is_non_gemini_group(line) and not re.search(r"\d+\s*%", line):
                cur_group = "other"
                continue
            if _is_non_gemini_group(line) or (cur_group == "other" and "gemini" not in low):
                continue
            wk = _window_key(line)
            if not wk:
                continue
            m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", line)
            if not m_pct:
                continue
            val = round(float(m_pct.group(1)))
            if re.search(r"\b(?:used|spent|consumed|utiliz)\b", low) and not re.search(r"\b(?:left|remain|avail)\b", low):
                used_pct = val
            else:
                # `agy usage` prints how much is left (remaining %) by default
                used_pct = max(0, min(100, 100 - val))
            m_reset = re.search(r"(?:resets?|refresh(?:es)?)\s*(?:in|at|:)?\s*([^|\t\n]+)$", line, re.I)
            resets = m_reset.group(1).strip() if m_reset else None
            prio = 2 if ("gemini" in low or cur_group == "gemini") else 1
            record(wk[0], wk[1], used_pct, resets, prio)

    if not found:
        return None
    order = {"five_hour": 0, "seven_day": 1}
    windows = [found[k][1] for k in sorted(found, key=lambda x: order.get(x, 9))]
    return _finalize_quota({"at": now_iso, "source": "agy", "windows": windows})


def agy_quota(refresh=False, agy=None):
    """Gemini 5-hour and weekly quota from Antigravity CLI (`agy usage --json`), using subscription-only env.
    When refresh=False, returns cached disk/memory quota without blocking; when refresh=True, queries `agy usage` live."""
    global _agy_quota_checked_at
    with _lock:
        if not _agy_quota:
            try:
                _agy_quota.update(json.load(open(AGY_QUOTA, encoding="utf-8")))
            except (OSError, ValueError):
                pass
        if not refresh:
            return _finalize_quota(_agy_quota) if _agy_quota.get("windows") else None

    ag = agy or agy_binary()
    if not ag:
        return {"windows": [], "error": "Antigravity CLI (agy) is not installed on this Mac."}
    env = dict(os.environ)
    env["PATH"] = ":".join([os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin", os.path.dirname(sys.executable), env.get("PATH", "")])
    env = subscription_only_env(env)

    parsed = None
    last_err = ""
    for args in ([ag, "usage", "--json"], [ag, "usage"]):
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL, env=env)
        except subprocess.TimeoutExpired:
            last_err = "Antigravity CLI timed out while checking quota."
            continue
        except OSError as e:
            last_err = str(e)
            break
        out_text = (r.stdout or "").strip()
        err_text = (r.stderr or "").strip()
        parsed = parse_agy_usage(out_text)
        if parsed and parsed.get("windows"):
            break
        if err_text or out_text:
            last_err = clip(re.sub(r"\s+", " ", err_text or out_text), 220)

    if parsed and parsed.get("windows"):
        with _lock:
            _agy_quota.clear()
            _agy_quota.update({k: v for k, v in parsed.items() if k != "minutes_ago"})
            _agy_quota_checked_at = datetime.datetime.now().timestamp()
            try:
                os.makedirs(CONFIG_DIR, exist_ok=True)
                tmp = AGY_QUOTA + ".tmp"
                json.dump(_agy_quota, open(tmp, "w", encoding="utf-8"))
                os.replace(tmp, AGY_QUOTA)
            except OSError:
                pass
            return _finalize_quota(_agy_quota)

    with _lock:
        if _agy_quota.get("windows"):
            out = _finalize_quota(_agy_quota)
            out["refresh_error"] = last_err or "Could not refresh Gemini quota from Antigravity CLI."
            return out
    return {"windows": [], "error": last_err or "Could not read Gemini quota from Antigravity CLI. Make sure you are signed in to agy with Google AI Pro/Ultra (not an API key)."}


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
        c = _streams[path] = {"pos": 0, "lines": [], "result": None, "gem_buf": "", "limit": None}
    lines, result = c["lines"], c["result"]
    def flush_gem():
        if c["gem_buf"].strip():
            lines.append(c["gem_buf"].strip())
        c["gem_buf"] = ""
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
            et = ev.get("type")
            if et == "assistant":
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
            elif et == "message" and ev.get("role") == "assistant":
                # Gemini CLI stream-json assistant message (delta or full)
                text = ev.get("content")
                if isinstance(text, str):
                    if ev.get("delta"):
                        c["gem_buf"] += text
                    else:
                        flush_gem()
                        if text.strip():
                            lines.append(text.strip())
            elif et == "tool_use":
                # Gemini CLI top-level tool_use event
                flush_gem()
                inp = ev.get("parameters") if isinstance(ev.get("parameters"), dict) else {}
                detail = inp.get("command") or inp.get("query") or inp.get("pmid") or inp.get("doi") or inp.get("file_path") or inp.get("path") or inp.get("description") or ""
                lines.append(f"→ {str(ev.get('tool_name') or ev.get('name') or 'tool').replace('mcp__', '')}: {clip(str(detail).replace(chr(10), ' '))}")
            elif et == "error":
                flush_gem()
                msg = ev.get("message") or (ev.get("error") if isinstance(ev.get("error"), str) else json.dumps(ev.get("error") or ""))
                if str(msg).strip():
                    lines.append(clip(str(msg).strip(), 300))
            elif et == "result":
                flush_gem()
                if "status" in ev and "is_error" not in ev:
                    # Gemini CLI result event
                    stats = ev.get("stats") if isinstance(ev.get("stats"), dict) else {}
                    ok_flag = str(ev.get("status") or "").lower() == "success"
                    err_obj = ev.get("error")
                    err_text = err_obj.get("message", "") if isinstance(err_obj, dict) else str(err_obj or "")
                    result = {"ok": ok_flag, "text": err_text or (lines[-1] if lines else ""), "turns": stats.get("tool_calls"),
                              "cost_usd": None, "minutes": round((stats.get("duration_ms") or 0) / 60000, 1)}
                else:
                    result = {"ok": not ev.get("is_error"), "text": ev.get("result", ""), "turns": ev.get("num_turns"),
                              "cost_usd": ev.get("total_cost_usd"), "minutes": round((ev.get("duration_ms") or 0) / 60000, 1)}
            elif ev.get("event") == "step_update":
                # Antigravity CLI (agy) stream-json step_update event
                su = ev.get("step_update") if isinstance(ev.get("step_update"), dict) else {}
                stype = su.get("step_type")
                if stype == "agent_response":
                    delta = su.get("text_delta")
                    if isinstance(delta, str):
                        c["gem_buf"] += delta
                    if su.get("state") == "DONE":
                        flush_gem()
                elif stype == "tool" and su.get("state") in ("DONE", "ERROR"):
                    flush_gem()
                    ti = su.get("tool_info") if isinstance(su.get("tool_info"), dict) else {}
                    inp = ti.get("parameters") if isinstance(ti.get("parameters"), dict) else {}
                    tname = str(su.get("tool_name") or ti.get("name") or "tool").replace("mcp__", "")
                    if inp.get("ServerName") and inp.get("ToolName"):          # Antigravity names a search server's tool this way
                        tname = f"{inp['ServerName']}__{inp['ToolName']}"
                    args = inp.get("Arguments") if isinstance(inp.get("Arguments"), dict) else inp
                    detail = (inp.get("CommandLine") or args.get("command") or args.get("query") or args.get("pmid")
                              or args.get("doi") or inp.get("Path") or inp.get("file_path") or inp.get("path") or inp.get("AbsolutePath")
                              or inp.get("TargetFile") or args.get("description") or "")
                    line = f"→ {tname}: {clip(str(detail).replace(chr(10), ' '))}"
                    if su.get("state") == "ERROR":
                        err = ti.get("error") if isinstance(ti.get("error"), dict) else {}
                        line += f" (failed: {clip(str(err.get('message') or 'error').replace(chr(10), ' '), 120)})"
                    lines.append(line)
            elif ev.get("event") == "result":
                # Antigravity CLI (agy) stream-json terminal result event
                flush_gem()
                res_obj = ev.get("result") if isinstance(ev.get("result"), dict) else {}
                ok_flag = str(res_obj.get("status") or "").upper() == "SUCCESS"
                err_text = str(res_obj.get("error") or "")
                resp_text = str(res_obj.get("response") or "")
                result = {"ok": ok_flag, "text": err_text or resp_text or (lines[-1] if lines else ""),
                          "turns": res_obj.get("num_turns"), "cost_usd": None,
                          "minutes": round((res_obj.get("duration_seconds") or 0) / 60, 1)}
            elif et == "rate_limit_event":
                info = ev.get("rate_limit_info") if isinstance(ev.get("rate_limit_info"), dict) else {}
                if info.get("status") == "rejected":       # the plan's usage window is full: nothing goes on before it resets
                    c["limit"] = {"window": info.get("rateLimitType"), "resets": info.get("resetsAt") if isinstance(info.get("resetsAt"), (int, float)) else None}
                elif info.get("status"):
                    c["limit"] = None
                try:
                    note_quota(ev.get("rate_limit_info"), ev.get("written_at"))
                except Exception:                  # an odd usage event must not hide the rest of the log
                    pass
        if c["gem_buf"].strip() and result is not None:
            flush_gem()
    except OSError:
        pass
    del lines[:-600]
    c["result"] = result
    return list(lines), result


def session_limit(path):
    """{"window", "resets" (epoch or None)} when the session of this log ended at a usage limit of the
    plan, as Claude Code itself reported it, else None. Call it after read_stream()."""
    with _lock:
        c = _streams.get(path) or {}
        return dict(c["limit"]) if c.get("limit") else None


def plan_blocked_until():
    """When the plan can be used again (epoch), if the newest usage report says a window is full
    and that window has not reset since; else None."""
    q = quota()
    if not q or q.get("status") != "rejected":
        return None
    ends = []
    for w in q["windows"]:
        if w.get("status") == "rejected" and w.get("resets") and not w["reset_passed"]:
            ends.append(datetime.datetime.fromisoformat(w["resets"]).timestamp())
    return max(ends) if ends else None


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
    arrive); what is missing is said in the step's note instead of holding the bar back. A stage
    the run had no need for (a search that found no eligible article has nothing to fetch) is over too."""
    run = run or {}
    steps, total = [], 0.0
    for key, label in PIPELINE:
        status = str(run.get("stages", {}).get(key) or "")
        part = 1.0 if status.startswith("completed") else 0.0
        step = {"label": label, "done": int(part), "total": 1}
        if status.lower().startswith(("skipped", "not applicable")):
            part, step["done"], step["note"] = 1.0, 1, "not needed"
        elif key == "download" and run.get("total"):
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
    # if that pid is a Claude Code, Antigravity CLI, or Gemini CLI process
    cmd_str = _ps(pid, "command").lower()
    return "claude" in cmd_str or "gemini" in cmd_str or "agy" in cmd_str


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


def run_states():
    """Every search with its state, for the watch that tells the user when one has ended."""
    out = []
    for f in sorted(glob.glob(os.path.join(DIR, "*", "session.json")), reverse=True)[:20]:
        try:
            out.append(summary(os.path.dirname(f))[1])
        except (OSError, ValueError, KeyError, IndexError):
            continue
    return out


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


def search_tools_note():
    """Which tool of search_server.py stands for which tool the skills name."""
    return """- Search only with the tools of the servers led-pubmed and led-crossref. Other PubMed or Crossref
  tools you may see are not part of this work: their searches are not recorded and do not count.
  The tools stand for the ones the skills name:
    search_articles                -> mcp__led-pubmed__pubmed_search (up to 200 records per call; offset
                                      reads on, date_from and date_to limit the publication date)
    get_article_metadata           -> mcp__led-pubmed__pubmed_get_article (up to 50 PMIDs per call)
    find_related_articles          -> mcp__led-pubmed__pubmed_related (kind similar, references or cited_by;
                                      up to 10 PMIDs per call)
    convert_article_ids            -> pubmed_search with "<doi>"[AID]
    lookup_article_by_citation     -> pubmed_search with the title in quotes and [Title]
    crossref_search                -> mcp__led-crossref__crossref_search (100 records per call; offset reads on)
    crossref_get_work              -> mcp__led-crossref__crossref_get_work (with the reference list)
  There is no full-text tool. A record listed once in this session is only counted when another
  search finds it again, so overlapping searches cost little. A call that failed was not made:
  repeat it, if need be in other words. When a subagent searches, let it pass show_all=true."""


# ----------------------------------------------------------------------------- starting and stopping
def prompt(st, d, skill, resumed, provider="claude"):
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    cli_name = "Antigravity CLI" if provider == "agy" else ("Gemini CLI" if provider == "gemini" else "Claude Code")
    sandbox_line = ("""- The whole session runs in a sandbox: your file tools and your shell commands can write only
  in the working directory and the temporary folder. If something fails with "Operation not
  permitted", do not look for a way around it (no BypassSandbox, no other path): say so in
  report.md and go on.
""" if provider in ("gemini", "agy") else "")
    text = f"""Use the skill "{SKILL_NAME}". Its files are in "{skill}": read "{skill}/SKILL.md" first, then
the reference files it names (in "{skill}/references"), and follow the skill exactly.

analyte: {st['analyte']}
mode: {st['mode']}{' (the skill calls the fast search "quick")' if st['mode'] == 'quick' else ''}
"""
    if st.get("notes"):
        text += f"note from the user about the analyte or the scope: {st['notes']}\n"
    text += f"""
Environment note from the program that started this session (the EFLM Database Manager): you are
running unattended, directly on the user's Mac in {cli_name}.
- Your working directory "{d}" is the run folder of this search. Write the working files there
  under exactly these names: search_log.json, candidates.json, merged.json, evidence.csv,
  report.md. The program reads search_log.json and evidence.csv while you work to show the
  progress, so rewrite each of them completely and validly after every round of searching.
- Run the skill's scripts as plain commands, for example:
  python3 "{skill}/scripts/merge_candidates.py" candidates.json --out merged.json
  python3 "{skill}/scripts/coverage_check.py" search_log.json --mode {st['mode']}
  python3 "{skill}/scripts/validate_table.py" evidence.csv --candidates merged.json
  python3 "{skill}/scripts/build_report.py" evidence.csv --analyte "{st['analyte']}" --out report.md
{search_tools_note()}
- Only these shell commands are available: python3, sleep, ls, cat, head, tail, grep, wc, find,
  mkdir, cp, date, echo. There is no web access other than the PubMed and Crossref tools.
{sandbox_line}- Nobody is watching. Ask no questions. If the analyte is ambiguous, take its most common meaning
  in the clinical laboratory and say which one you took in the first line of the report. If the
  PubMed or the Crossref tools keep failing, write what happened into report.md, say it in your
  final message, and stop.
- The scope of the list, which wins where the skill says otherwise:
{SKR.SCOPE_RULE}
  Do not list something in evidence.csv that only changes the true level. Name such things in one short
  paragraph of report.md, "Not listed: true changes of the level".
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


def start(p, claude, servers, sandbox=True, gemini=None, agy=None):
    """Start a new search, or continue an existing one (p['continue'] = its id). Returns the id."""
    skill = skill_dir()
    if not skill:
        raise Problem("The skill is not installed on this Mac.")
    os.makedirs(DIR, exist_ok=True)
    now = datetime.datetime.now()
    model = str(p.get("model") or "").strip()
    effort = str(p.get("effort") or "").strip()
    effort = effort if effort in EFFORTS else ""
    provider = provider_of(model)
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
    log_path = os.path.join(d, f"session-{len(st['attempts']) + 1}.jsonl")
    env = dict(os.environ)
    env["PATH"] = ":".join([os.path.expanduser("~/.local/bin"), "/opt/homebrew/bin", "/usr/local/bin", os.path.dirname(sys.executable), env.get("PATH", "")])
    if provider == "gemini":
        rt = gemini_runtime(model)
        if rt == "agy":
            ag = agy or agy_binary()
            if not ag:
                raise Problem("Antigravity CLI (agy) was not found on this Mac. Run manager/setup_antigravity.sh in Terminal and sign in with your Google AI Pro account.")
            write_agy_mcp_config(d, servers)
            env = subscription_only_env(env)
            # the search writes only into its own folder; the skill's folder is closed, because the
            # manager itself runs the skill's check scripts afterwards, and so is the server list
            cmd = agy_command(ag, prompt(st, d, skill, resumed, provider="agy"), model, effort, [d],
                              protected=[skill, os.path.join(d, ".agents")], sandbox=sandbox)
        else:
            gem = gemini or gemini_binary()
            if not gem:
                raise Problem("Gemini CLI was not found on this Mac. Install it (e.g. brew install gemini-cli) and try again.")
            gem_cfg = write_gemini_settings(os.path.join(d, ".gemini", "settings.json"), servers, model=model, effort=effort)
            env = subscription_only_env(env)
            env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"
            env["GEMINI_CLI_SYSTEM_SETTINGS_PATH"] = gem_cfg
            cmd = [gem, "-p", prompt(st, d, skill, resumed, provider="gemini"), "--model", model, "--output-format", "stream-json",
                   "--approval-mode", "yolo"]
            if servers:
                cmd += ["--allowed-mcp-server-names", ",".join(sorted(servers.keys()))]
            cmd = google_cli_command(cmd, "gemini", [d], protected=[skill, os.path.join(d, ".gemini")], sandbox=sandbox)
    else:
        mcp = os.path.join(d, "mcp.json")
        json.dump({"mcpServers": servers}, open(mcp, "w", encoding="utf-8"))
        os.chmod(mcp, 0o600)                           # the server definitions may hold keys
        cmd = [claude, "-p", prompt(st, d, skill, resumed, provider="claude"), "--output-format", "stream-json", "--verbose",
               "--mcp-config", mcp, "--strict-mcp-config", "--add-dir", skill, "--allowed-tools", *TOOLS, edit_rule(d)]
        if model:
            cmd += ["--model", model]
        if effort:
            cmd += ["--effort", effort]
        if sandbox:                                    # the search writes only into its own folder
            # the skill's folder is given to the session for reading; it is closed for writing, because
            # the manager itself runs the skill's two check scripts afterwards, outside any sandbox
            cmd += ["--settings", json.dumps(sandbox_settings(protected=[skill], unreadable=[mcp]))]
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
