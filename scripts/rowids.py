# -*- coding: utf-8 -*-
"""Permanent row identifiers.

A row id is `<prefix>.<table stem>.<NNNN>`. It is given to a row once and stays with it:
deleting or rejecting another row does not change it, the number of a removed row is never
used again, and a correction of a cell keeps the id of the row it corrects.

The ledger `meta/row_ids.csv` is what makes this possible. It is the one file under meta/ that
is not regenerated from scratch: the build reads it, gives every row of every table its id from
it, adds new rows, retires rows that are gone, and writes it back. It is committed with the
evidence tables. Never edit it by hand.

  row_id    the identifier
  status    active | retired
  sha       hash of the 29 cells of the row as they were last seen
  cols      one short hash per cell, to recognise the same row after a correction (active rows)
  added     the release or date the id was first given
  retired   the date the row was last seen missing (retired rows)

How a table's rows get their ids
  1. A row whose 29 cells are exactly those of an active id keeps that id, wherever it stands.
  2. A row left over keeps the id of a missing ledger row only if it stands at the same place
     (between the same neighbours), is nearly the same row (24 of 29 cells), and no other row or
     id there is as close. This recognises a correction typed into the file by hand. The manager
     does not depend on it: it writes its corrections and deletions into the ledger itself
     (correct, retire), so an id is never passed on by resemblance.
  3. Every other row is new and gets the next number of its table that was never used.
  4. Ids whose row is gone are retired. A retired id is never given again.

The ledger was first written from release v0.4.1 (the archived release), so every row that
existed then has the id it had there.

Command line (maintenance; the build does not need it)
  python3 scripts/rowids.py --check                 verify the ledger against the tables
  python3 scripts/rowids.py --seed-from <git ref>   write the ledger a release would have had
"""
import csv, hashlib, os, re, subprocess, sys

FIELDS = ["row_id", "status", "sha", "cols", "added", "retired"]
NEARLY_SAME = 24                 # of 29 cells: below this a row is not a hand-made correction of another


def _sha(cells):
    h = hashlib.sha1()
    for c in cells:
        h.update((c or "").encode("utf-8"))
        h.update(b"\x1f")
    return h.hexdigest()[:20]


def _cols(cells):
    return "".join(hashlib.sha1((c or "").encode("utf-8")).hexdigest()[:3] for c in cells)


def _same_cells(a, b):
    return sum(1 for i in range(0, min(len(a), len(b)), 3) if a[i:i + 3] == b[i:i + 3])


def table_key(prefix, stem):
    return f"{prefix}.{stem}."


def load(path):
    """{table key: [entry, ...]} in file order (active entries stand in table order)."""
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8", newline="") as fh:
        for e in csv.DictReader(fh):
            out.setdefault(e["row_id"][:e["row_id"].rindex(".") + 1], []).append(e)
    return out


def committed_active(root):
    """The ids that are active in the ledger of the last commit (empty outside a git checkout)."""
    import io, subprocess
    try:
        out = subprocess.run(["git", "-C", root, "show", "HEAD:meta/row_ids.csv"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    if out.returncode != 0:
        return frozenset()
    return frozenset(e["row_id"] for e in csv.DictReader(io.StringIO(out.stdout, newline="")) if e.get("status") == "active")


def save(path, ledger):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        for key in sorted(ledger):
            entries = ledger[key]
            for e in [x for x in entries if x["status"] == "active"] + sorted((x for x in entries if x["status"] != "active"), key=lambda x: x["row_id"]):
                w.writerow({k: e.get(k, "") for k in FIELDS})
    os.replace(tmp, path)


def assign(ledger, prefix, stem, rows, today, write=True, revivable=()):
    """ids for the rows of one table, in order. rows: list of cell tuples (the 29 cells, in the
    order of the header). With write=True the ledger is updated in memory (new ids, retired ids,
    corrected rows); with write=False nothing changes and a row the ledger does not know gets ''.

    revivable: ids that are active in the last commit. A build between two saves of a table can
    retire rows that are back, unchanged, at the next build; such a row takes its id again instead
    of a new one, because the retirement was never part of the record. An id retired in a commit
    is not in this set and never returns."""
    key = table_key(prefix, stem)
    entries = ledger.get(key, [])
    active = [e for e in entries if e["status"] == "active"]
    by_sha = {}
    for e in active:
        by_sha.setdefault(e["sha"], []).append(e)
    shas = [_sha(r) for r in rows]
    got = [None] * len(rows)
    for i, s in enumerate(shas):                         # 1. the same row, wherever it stands
        if by_sha.get(s):
            got[i] = by_sha[s].pop(0)
    if revivable and any(g is None for g in got):       # 1b. the same row, retired but never committed as retired
        undo = {}
        for e in entries:
            if e["status"] == "retired" and e["row_id"] in revivable:
                undo.setdefault(e["sha"], []).append(e)
        for i, s in enumerate(shas):
            if got[i] is None and undo.get(s):
                e = undo[s].pop(0)
                got[i] = e
                if write:
                    e.update(status="active", cols=_cols(rows[i]), retired="")
    used = {id(e) for e in got if e is not None}
    lost = [e for e in active if id(e) not in used]

    # 2. corrections made by hand in the file: a leftover row keeps the id of a missing ledger row
    #    only when it stands at the same place (between the same neighbours), is nearly the same
    #    row, and nothing else there is as close - neither another row to that id nor another id
    #    to that row. Anything less certain is a new row. (The manager does not rely on this: it
    #    records its own corrections and deletions in the ledger, see correct() and retire().)
    if lost and any(g is None for g in got):
        def gaps(sequence, is_anchor, name):
            out, prev, run = {}, None, []
            for item in sequence:
                if is_anchor(item):
                    if run:
                        out[(prev, name(item))] = run
                    prev, run = name(item), []
                else:
                    run.append(item)
            if run:
                out[(prev, None)] = run
            return out
        new_gaps = gaps(list(range(len(rows))), lambda i: got[i] is not None, lambda i: got[i]["row_id"])
        old_gaps = gaps(active, lambda e: id(e) in used, lambda e: e["row_id"])
        for where, idxs in new_gaps.items():
            olds = old_gaps.get(where)
            if not olds:
                continue
            sim = {(i, n): _same_cells(_cols(rows[i]), e.get("cols") or "") for i in idxs for n, e in enumerate(olds)}
            for (i, n), v in sim.items():
                if v < NEARLY_SAME:
                    continue
                if any(w >= v for (a, b), w in sim.items() if (a == i) != (b == n)):
                    continue                             # a rival is as close: not certain enough
                e = olds[n]
                got[i] = e
                used.add(id(e))
                if write:
                    e["sha"], e["cols"] = shas[i], _cols(rows[i])

    if not write:
        return [e["row_id"] if e is not None else "" for e in got]

    # 3. new rows: the next number of this table that was never used
    top = max([int(e["row_id"][len(key):]) for e in entries if e["row_id"][len(key):].isdigit()] or [0])
    for i, e in enumerate(got):
        if e is None:
            top += 1
            e = {"row_id": f"{key}{top:04d}", "status": "active", "sha": shas[i], "cols": _cols(rows[i]), "added": today, "retired": ""}
            entries.append(e)
            got[i] = e
            used.add(id(e))
    # 4. rows that are gone
    for e in active:
        if id(e) not in used:
            e.update(status="retired", cols="", retired=today)
    # keep active entries in table order (the order corrections are recognised by)
    order = {id(e): n for n, e in enumerate(got)}
    entries.sort(key=lambda e: (0, order[id(e)]) if id(e) in order else (1, 0))
    ledger[key] = entries
    return [e["row_id"] for e in got]


def retire(ledger, row_ids, today):
    """Retire these ids now (their rows are being deleted). A retired id is never offered again,
    so a row added in the same step cannot inherit it, however much it resembles the old row."""
    wanted = set(row_ids)
    for entries in ledger.values():
        for e in entries:
            if e["row_id"] in wanted and e["status"] == "active":
                e.update(status="retired", cols="", retired=today)


def correct(ledger, row_id, cells):
    """Record that the row with this id now has these cells (a correction of the row). Returns
    False when the id is not an active one."""
    for entries in ledger.values():
        for e in entries:
            if e["row_id"] == row_id and e["status"] == "active":
                e["sha"], e["cols"] = _sha(cells), _cols(cells)
                return True
    return False


def retire_missing_tables(ledger, present_keys, today):
    """Ids of tables that no longer exist are retired too."""
    for key, entries in ledger.items():
        if key not in present_keys:
            for e in entries:
                if e["status"] == "active":
                    e.update(status="retired", cols="", retired=today)


def read_table(text):
    """Rows of an evidence table as cell tuples in header order; empty lines are not rows."""
    import io
    rd = csv.DictReader(io.StringIO(text, newline=""))
    hdr = rd.fieldnames or []
    return hdr, [tuple((r.get(c) or "") for c in hdr) for r in rd if has_content(r)]


def has_content(row):
    """A line of a table is a row when any cell holds something (cells beyond the header count too)."""
    return any((" ".join(v) if isinstance(v, list) else (v or "")).strip() for v in row.values())


# ------------------------------------------------------------------------------ command line
def _git(root, *args):
    return subprocess.run(["git", "-C", root, *args], capture_output=True).stdout.decode("utf-8-sig")


def seed(root, ref):
    """The ledger of a release: every row of every table at that git ref, numbered by position,
    as releases up to v0.4.1 were numbered."""
    ns = {}
    exec(_git(root, "show", f"{ref}:scripts/registry.py"), ns)
    ledger = {}
    for name in _git(root, "ls-tree", "-r", "--name-only", ref).splitlines():
        m = re.fullmatch(r"([^/]+)/database/([^/]+)\.csv", name)
        if not m or m.group(1) not in ns["ANALYTES"]:
            continue
        _, rows = read_table(_git(root, "show", f"{ref}:{name}"))
        key = table_key(ns["ANALYTES"][m.group(1)]["prefix"], m.group(2))
        ledger[key] = [{"row_id": f"{key}{i:04d}", "status": "active", "sha": _sha(r), "cols": _cols(r), "added": ref.lstrip("v"), "retired": ""}
                       for i, r in enumerate(rows, 1)]
    return ledger


def check(root):
    """Problems of the ledger against the tables on disk (an empty list when all is well)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import registry as R
    ledger = load(os.path.join(root, "meta", "row_ids.csv"))
    probs, seen = [], set()
    for entries in ledger.values():
        for e in entries:
            if e["row_id"] in seen:
                probs.append(f"{e['row_id']} stands twice in the ledger")
            seen.add(e["row_id"])
    for folder in sorted(R.TABLE_MAP):
        for table in sorted(R.TABLE_MAP[folder]):
            with open(os.path.join(root, folder, "database", table), encoding="utf-8", newline="") as fh:
                _, rows = read_table(fh.read())
            ids = assign(ledger, R.ANALYTES[folder]["prefix"], re.sub(r"\.csv$", "", table), rows, "", write=False)
            missing = sum(1 for i in ids if not i)
            if missing:
                probs.append(f"{folder}/database/{table}: {missing} rows have no id in the ledger (run the build)")
            if len(set(i for i in ids if i)) != len([i for i in ids if i]):
                probs.append(f"{folder}/database/{table}: one id is given to two rows")
    return probs


if __name__ == "__main__":
    ROOT = os.environ.get("CLED_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if len(sys.argv) == 3 and sys.argv[1] == "--seed-from":
        save(os.path.join(ROOT, "meta", "row_ids.csv"), seed(ROOT, sys.argv[2]))
        print(f"meta/row_ids.csv written as of {sys.argv[2]}; run the build to bring it to the tables as they are now")
    elif sys.argv[1:] == ["--check"]:
        problems = check(ROOT)
        print("\n".join(problems) if problems else "the ledger agrees with the tables")
        sys.exit(1 if problems else 0)
    else:
        print(__doc__)
