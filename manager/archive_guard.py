#!/usr/bin/env python3
"""Runs the literature archive's own tool for an unattended research session, after checking
what the session passes to it.

The archive tool moves downloaded files and starts the PDF converter, so it has to run outside
the session's sandbox. Called freely it could also be made to read any file of this Mac into the
archive (a report's summary file, a parameter file) or to work on another folder. This program is
what the sandbox lets run outside instead: it fixes the archive, refuses a second one, and lets a
path argument through only when it lies inside the archive or the temporary folder.

A session that belongs to one run is started with that run fixed as well. It can then neither
work on another run nor open a new one, so that sessions running side by side stay apart.

The guard also asks search_check.py before a session closes its literature search or queues the
downloads: a search with gaps is not accepted as completed. `search-check` shows what is missing.

    python3 archive_guard.py "<archive>" [--run "<run folder>"] <command> [options]
"""
import json, os, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import search_check as SC  # noqa: E402

PATH_OPTIONS = ("--run-dir", "--json-file", "--input", "--csv", "--summary-file")     # the options of the tool that name a file or folder
REFUSED_COMMANDS = ("migrate",)                                                     # reorganises the whole archive: never part of a run


def option_of(token):
    """The path option a token stands for ('--run' and '--run-dir=x' are '--run-dir'), or None.
    The tool reads options the way argparse does: any unambiguous beginning of a name counts."""
    name = token.split("=", 1)[0]
    if not name.startswith("--") or len(name) < 3 or name == "--json":
        return None
    return next((o for o in PATH_OPTIONS if o.startswith(name)), None)


def inside(path, roots):
    real = os.path.realpath(path)
    return any(real == r or real.startswith(r + os.sep) for r in roots)


def is_run(archive, run, value):
    """Whether a --run-dir names the session's own run: by its folder or by its run_id."""
    if any(os.path.realpath(os.path.join(base, value)) == run for base in (archive, run)):
        return True
    try:
        return json.load(open(os.path.join(run, "00_parameters.json"), encoding="utf-8")).get("run_id") == value
    except (OSError, ValueError, AttributeError):
        return False


def check(archive, args, run=None):
    """None when the arguments may be passed on, else the reason they are refused. `run` is the
    folder of the only run the session may work on."""
    run = os.path.realpath(run) if run else None
    roots = [run or os.path.realpath(archive)] + sorted({os.path.realpath(p) for p in (tempfile.gettempdir(), "/tmp")})
    values, run_dir, i = [], None, 0
    while i < len(args):
        tok = args[i]
        name = tok.split("=", 1)[0]
        if name.startswith("--") and len(name) >= 3 and "--archive".startswith(name):
            return "the archive is fixed by the manager; --archive is not accepted"
        opt = option_of(tok)
        if opt:
            if "=" in tok:
                value = tok.split("=", 1)[1]
            elif i + 1 < len(args):
                i += 1
                value = args[i]
            else:
                return f"{opt} needs a value"
            values.append((opt, value))
            if opt == "--run-dir":
                run_dir = value
        i += 1
    if args[:1] and args[0] in REFUSED_COMMANDS:
        return "this command is not available to a session"
    if run and args[:1] == ["init-run"]:
        return "the run of this session is open already; it works on that run only"
    bases = [run] if run else [archive] + ([os.path.join(archive, run_dir)] if run_dir else [])
    for opt, value in values:
        if run and opt == "--run-dir":
            if not is_run(archive, run, value):
                return f"{opt} {value!r}: this session works on its own run only"
            continue
        if not value or value.startswith("~") or ".." in value.replace("\\", "/").split("/"):
            return f"{opt} {value!r}: only a path inside the archive is accepted"
        # a relative path is read from the archive (the working folder) or from the run folder
        for base in bases:
            if not inside(os.path.join(base, value), roots):
                return f"{opt} {value!r}: this path is outside the {'run folder' if run else 'archive'}"
    return None


def value_of(args, option):
    """The value of an option, written as `--x value` or `--x=value`; the last one counts."""
    value = None
    for i, tok in enumerate(args):
        if tok == option and i + 1 < len(args):
            value = args[i + 1]
        elif tok.startswith(option + "="):
            value = tok.split("=", 1)[1]
    return value


def screening_stage(run, args):
    """(the screening stage as it is, the change this call makes to it)."""
    def stage(d):
        s = ((d.get("stages") if isinstance(d, dict) else None) or {})
        s = s.get("screening") if isinstance(s, dict) else None
        return s if isinstance(s, dict) else {"status": s} if isinstance(s, str) else {}
    try:
        now = stage(json.load(open(os.path.join(run, "00_parameters.json"), encoding="utf-8")))
    except (OSError, ValueError):
        now = {}
    change = {}
    try:
        if value_of(args, "--json-file"):
            change = stage(json.load(open(os.path.join(run, value_of(args, "--json-file")), encoding="utf-8")))
        if value_of(args, "--json"):
            change = dict(change, **stage(json.loads(value_of(args, "--json"))))
    except (OSError, ValueError):
        pass                                         # the tool itself says what is wrong with it
    return now, change


def search_gaps(run, args):
    """What the literature search still needs before this call may be made."""
    now, change = screening_stage(run, args)
    if str(now.get("status") or "").lower().startswith(("completed", "skipped")):
        return []                                    # closed already: a later session works on something else
    closing = args[0] == "update-params" and str(change.get("status") or "").lower().startswith(("completed", "skipped", "not applicable"))
    return SC.gaps(run, change.get("search_gaps") or now.get("search_gaps")) if closing or args[0] == "queue" else []


def main(argv):
    if len(argv) < 3:
        sys.exit("archive_guard: usage: archive_guard.py <archive> <command> [options]")
    archive, args, run = os.path.abspath(argv[1]), argv[2:], None
    if args[0] == "--run":
        if len(args) < 3:
            sys.exit("archive_guard: --run needs a run folder and a command")
        run, args = os.path.join(archive, args[1]), args[2:]
        if not inside(run, [os.path.realpath(archive)]) or not os.path.isfile(os.path.join(run, "00_parameters.json")):
            sys.exit(f"archive_guard: {run} is not a run of this archive")
    tool = os.path.join(archive, "_system", "tools", "literature_archive.py")
    if not os.path.isfile(tool):
        sys.exit(f"archive_guard: {archive} is not a literature archive (no _system/tools/literature_archive.py)")
    why = check(archive, args, run)
    if why:
        sys.exit(f"archive_guard: refused. {why}. Nothing was run.")
    if run and args[0] == "search-check":
        missing = SC.gaps(run, screening_stage(run, [])[0].get("search_gaps"))
        print("Searches of this run: " + SC.summary(run))
        print("\n".join(["Still missing:"] + ["- " + g for g in missing]) if missing else "Nothing is missing.")
        return
    missing = search_gaps(run, args) if run else []
    if missing:
        sys.exit("archive_guard: refused. The literature search is not complete, so the screening cannot be closed. Nothing was run. Still missing:\n"
                 + "\n".join("- " + g for g in missing)
                 + "\nMake these searches, screen what they find, and repeat this command.")
    os.chdir(run or archive)                         # where a relative path of the session is read from
    os.execv(sys.executable, [sys.executable, tool, "--archive", archive, *args])


if __name__ == "__main__":
    main(sys.argv)
