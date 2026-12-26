# -*- coding: utf-8 -*-
"""Which state of the data a build shows: the last commit that changed the data, and its date.

The date is the commit date, never the time of the build, so building the same commit twice
gives the same files. The paths below are everything that decides what a row says: the
evidence tables, the registry, the identifier files and the scripts that derive the fields.
Outside a git checkout, or when git is not installed, every field is null: nothing is guessed."""
import os, re, subprocess

DATA_PATHS = [":(glob)*/database/*.csv", "scripts/registry.py", "scripts/build_vocab.py",
              "scripts/build_meta.py", "scripts/build_dataset.py", "scripts/parquet_export.py",
              "scripts/textrules.py", "meta/identifier_corrections.csv", "meta/references_enriched.csv"]


def _git(root, *args):
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def data_version(root, rows):
    """{"commit", "date", "rows", "uncommitted"}: commit and date are null when they are not known.
    `uncommitted` is true when a data file differs from that commit (a build made before the
    change was committed), so such a build never passes for the commit it names."""
    out = {"commit": None, "date": None, "rows": rows, "uncommitted": False}
    top = _git(root, "rev-parse", "--show-toplevel")
    if not top or os.path.realpath(top) != os.path.realpath(root):
        return out                       # not a checkout of its own (an unpacked archive inside another repository)
    if _git(root, "rev-parse", "--is-shallow-repository") == "true":
        return out                       # without the history, git names the oldest commit it has, not the right one
    line = _git(root, "log", "-1", "--format=%H %cs", "--", *DATA_PATHS)
    m = re.fullmatch(r"([0-9a-f]{40,64}) (\d{4}-\d{2}-\d{2})", line or "")
    if m:
        out["commit"], out["date"] = m.group(1), m.group(2)
        out["uncommitted"] = bool(_git(root, "status", "--porcelain", "--untracked-files=all", "--", *DATA_PATHS))
    return out
