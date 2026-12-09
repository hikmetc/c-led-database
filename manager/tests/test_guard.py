#!/usr/bin/env python3
"""The guard in front of the archive tool (manager/archive_guard.py): what it passes on and
what it refuses."""
import os, subprocess, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import archive_guard as G  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


with tempfile.TemporaryDirectory() as top:
    top = os.path.realpath(top)
    archive, outside = os.path.join(top, "archive"), os.path.join(top, "outside")
    run = os.path.join(archive, "topic", "run1")
    os.makedirs(os.path.join(archive, "_system", "tools"))
    os.makedirs(os.path.join(run, "05_report"))
    os.makedirs(outside)
    tmp = os.path.join(top, "tmp")                     # the temporary folder of this test, apart from "outside"
    os.makedirs(tmp)
    G.tempfile.tempdir = tmp
    env = dict(os.environ, TMPDIR=tmp)
    open(os.path.join(outside, "secret.txt"), "w").write("secret")
    open(os.path.join(run, "05_report", "summary.md"), "w").write("summary")
    os.symlink(os.path.join(outside, "secret.txt"), os.path.join(run, "link.md"))
    os.symlink(outside, os.path.join(archive, "door"))
    open(os.path.join(archive, "_system", "tools", "literature_archive.py"), "w").write("import sys, os\nprint('RAN', os.getcwd(), *sys.argv[1:], sep='|')\n")
    c = lambda *a: G.check(archive, list(a))

    ok(c("list") is None and c("status", "--run-dir", run) is None and c("status", "--run-dir", "topic/run1") is None, "plain commands and a run folder inside the archive pass")
    ok(c("report", "--run-dir", run, "--summary-file", os.path.join(run, "05_report", "summary.md")) is None, "a file inside the archive passes")
    ok(c("report", "--run-dir", run, "--summary-file", "05_report/summary.md") is None, "a path relative to the run folder passes")
    ok(c("update-params", "--run-dir", run, "--json", '{"doi": "10.1/x", "path": "/etc/passwd", "up": "../.."}') is None, "a JSON value is not read as a path")
    ok(c("init-run", "--analyte", "pH", "--interferent", "a/b ..", "--aps-text", "3 %") is None, "free text with a slash is not read as a path")
    ok(c("report", "--run-dir", run, "--summary-file", os.path.join(tempfile.gettempdir(), "s.md")) is None, "a file in the temporary folder passes")

    ok(c("report", "--run-dir", run, "--summary-file", os.path.join(outside, "secret.txt")), "a file outside the archive is refused")
    ok(c("report", "--run-dir", run, "--summary-file=" + os.path.join(outside, "secret.txt")), "...also written with an equals sign")
    ok(c("report", "--run-dir", run, "--summ", os.path.join(outside, "secret.txt")), "...also with a shortened option name")
    ok(c("report", "--run-dir", run, "--summary-file", "~/.ssh/id_ed25519"), "a path in the home folder is refused")
    ok(c("report", "--run-dir", run, "--summary-file", "../../../outside/secret.txt"), "a path that climbs out is refused")
    ok(c("report", "--run-dir", run, "--summary-file", "link.md"), "a link inside the run folder that points outside is refused")
    ok(c("status", "--run-dir", os.path.join(archive, "door")), "a run folder that is a link to the outside is refused")
    ok(c("status", "--run-dir", outside) and c("update-params", "--run-dir", run, "--json-file", "/etc/passwd") and c("make-doi-list", "--run-dir", run, "--input", "/etc/passwd"),
       "every path option is checked")
    ok(c("--archive", outside, "list") and c("list", "--archive=" + outside) and c("list", "--arch", outside), "a second archive is refused, however it is written")
    ok(c("migrate") and c("migrate", "--force"), "the command that reorganises the archive is refused")
    ok(c("status", "--run-dir"), "an option without its value is refused")

    guard = os.path.join(os.path.dirname(os.path.abspath(G.__file__)), "archive_guard.py")
    r = subprocess.run([sys.executable, guard, archive, "status", "--run-dir", run], capture_output=True, text=True, cwd=top, env=env)
    ok(r.returncode == 0 and r.stdout.strip() == f"RAN|{archive}|--archive|{archive}|status|--run-dir|{run}", "an accepted call runs the tool of this archive, in the archive, with the archive fixed")
    r = subprocess.run([sys.executable, guard, archive, "report", "--run-dir", run, "--summary-file", os.path.join(outside, "secret.txt")], capture_output=True, text=True, env=env)
    ok(r.returncode != 0 and "RAN" not in r.stdout and "refused" in r.stderr, "a refused call runs nothing")
    r = subprocess.run([sys.executable, guard, outside, "list"], capture_output=True, text=True)
    ok(r.returncode != 0 and "not a literature archive" in r.stderr, "a folder without the tool is not an archive")
print(f"guard checks: all {n} passed")
