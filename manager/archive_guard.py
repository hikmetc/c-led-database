#!/usr/bin/env python3
"""Runs the literature archive's own tool for an unattended research session, after checking
what the session passes to it.

The archive tool moves downloaded files and starts the PDF converter, so it has to run outside
the session's sandbox. Called freely it could also be made to read any file of this Mac into the
archive (a report's summary file, a parameter file) or to work on another folder. This program is
what the sandbox lets run outside instead: it fixes the archive, refuses a second one, and lets a
path argument through only when it lies inside the archive or the temporary folder.

    python3 archive_guard.py "<archive>" <command> [options]
"""
import os, sys, tempfile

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


def check(archive, args):
    """None when the arguments may be passed on, else the reason they are refused."""
    roots = [os.path.realpath(archive)] + sorted({os.path.realpath(p) for p in (tempfile.gettempdir(), "/tmp")})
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
    bases = [archive] + ([os.path.join(archive, run_dir)] if run_dir else [])
    for opt, value in values:
        if not value or value.startswith("~") or ".." in value.replace("\\", "/").split("/"):
            return f"{opt} {value!r}: only a path inside the archive is accepted"
        # a relative path is read from the archive (the working folder) or from the run folder
        for base in bases:
            if not inside(os.path.join(base, value), roots):
                return f"{opt} {value!r}: this path is outside the archive"
    return None


def main(argv):
    if len(argv) < 3:
        sys.exit("archive_guard: usage: archive_guard.py <archive> <command> [options]")
    archive, args = os.path.abspath(argv[1]), argv[2:]
    tool = os.path.join(archive, "_system", "tools", "literature_archive.py")
    if not os.path.isfile(tool):
        sys.exit(f"archive_guard: {archive} is not a literature archive (no _system/tools/literature_archive.py)")
    why = check(archive, args)
    if why:
        sys.exit(f"archive_guard: refused. {why}. Nothing was run.")
    os.chdir(archive)
    os.execv(sys.executable, [sys.executable, tool, "--archive", archive, *args])


if __name__ == "__main__":
    main(sys.argv)
