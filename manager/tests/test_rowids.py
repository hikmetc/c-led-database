#!/usr/bin/env python3
"""Permanent row ids (scripts/rowids.py): what keeps an id, what gets a new one, and that a
number is never used twice. Works on a ledger in memory and in a temporary file; no repository
file is touched."""
import os, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts"))
import rowids as R  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


def row(tag, **changed):
    """A 29-cell row; `tag` makes it a different measurement, `changed` corrects single cells."""
    cells = [f"{tag}-c{i}" if i in (1, 8, 9, 10, 11, 15, 16) else f"study-c{i}" for i in range(29)]
    for k, v in changed.items():
        cells[int(k[1:])] = v
    return tuple(cells)


def ids(ledger, rows, day="d"):
    return R.assign(ledger, "x", "table", rows, day)


def nums(xs):
    return [x.rsplit(".", 1)[1] for x in xs]


L = {}
a, b, c, d, e = (row(t) for t in "abcde")
ok(nums(ids(L, [a, b, c, d, e])) == ["0001", "0002", "0003", "0004", "0005"], "new rows are numbered in order")
ok(nums(ids(L, [a, b, c, d, e])) == ["0001", "0002", "0003", "0004", "0005"], "building again changes nothing")
ok(nums(ids(L, [a, b, d, e])) == ["0001", "0002", "0004", "0005"], "after a deletion every other row keeps its id")
ok([x["status"] for x in L["x.table."] if x["row_id"].endswith("0003")] == ["retired"], "the id of the deleted row is retired")
f = row("f")
ok(nums(ids(L, [a, b, d, e, f])) == ["0001", "0002", "0004", "0005", "0006"], "a new row gets a number that was never used, not the retired one")
g = row("g")
ok(nums(ids(L, [a, g, b, d, e, f])) == ["0001", "0007", "0002", "0004", "0005", "0006"], "a row inserted in the middle gets a new id and shifts nobody")
ok(nums(ids(L, [f, e, d, b, g, a])) == ["0006", "0005", "0004", "0002", "0007", "0001"], "reordering the rows changes no id")
ids(L, [a, g, b, d, e, f])

# corrections keep the id
b2 = row("b", c5="corrected value", c20="another corrected value")
ok(nums(ids(L, [a, g, b2, d, e, f])) == ["0001", "0007", "0002", "0004", "0005", "0006"], "a row with two corrected cells keeps its id")
ok(nums(ids(L, [a, g, b2, d, e, f])) == ["0001", "0007", "0002", "0004", "0005", "0006"], "...and is found by its new content afterwards")
d2, e2 = row("d", c3="fix"), row("e", c4="fix")
ok(nums(ids(L, [a, g, b2, d2, e2, f])) == ["0001", "0007", "0002", "0004", "0005", "0006"], "two neighbouring rows corrected at once keep their ids, in order")
# a correction in the same step as a deletion next to it
b3 = row("b", c5="corrected value", c20="another corrected value", c21="third")
ok(nums(ids(L, [a, g, b3, e2, f])) == ["0001", "0007", "0002", "0005", "0006"], "a correction beside a deleted row still keeps its id")
ok([x["status"] for x in L["x.table."] if x["row_id"].endswith("0004")] == ["retired"], "...and the deleted neighbour is retired")

# what is not a correction
z = tuple(f"other-{i}" for i in range(29))
got = nums(ids(L, [a, g, z, e2, f]))
ok(got == ["0001", "0007", "0008", "0005", "0006"], "a different row put where another stood gets a new id; the old id is retired")
h = row("h")                                             # same study as the retired rows, another measurement
got = nums(ids(L, [a, g, z, e2, f, h]))
ok(got[-1] == "0009", "a new measurement of the same study, added elsewhere, never inherits a retired id")
ok(len({x["row_id"] for x in L["x.table."]}) == len(L["x.table."]) == 9, "no number was ever given twice")

# identical rows are two rows
L2 = {}
ok(nums(R.assign(L2, "x", "t", [a, a, b], "d")) == ["0001", "0002", "0003"] and nums(R.assign(L2, "x", "t", [a, b, a], "d")) == ["0001", "0003", "0002"],
   "two identical rows have two ids")

# the ledger on disk: what was retired stays retired
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "meta", "row_ids.csv")
    R.save(path, L)
    back = R.load(path)
    ok(nums(R.assign(back, "x", "table", [a, g, z, e2, f, h], "later")) == got, "written and read back, every row has the same id")
    ok(nums(R.assign(back, "x", "table", [a, g, z, e2, f, h, row("i")], "later"))[-1] == "0010", "a number retired before the ledger was written is not used after it is read")
    ok(R.assign(back, "x", "table", [a, row("unknown")], "", write=False) == ["x.table.0001", ""], "looking ids up changes nothing and gives '' for a row the ledger does not know")
    R.retire_missing_tables(back, set(), "gone")
    ok(all(x["status"] == "retired" for x in back["x.table."]), "the ids of a table that no longer exists are retired")
print(f"row id checks: all {n} passed")
