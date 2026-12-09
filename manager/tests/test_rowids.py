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

# rows of one study resemble each other: resemblance alone must never pass an id on
def study(k, **changed):
    """Row k of one study: 26 of its 29 cells are the same in every row of the study."""
    cells = [f"same-{i}" for i in range(29)]
    cells[8], cells[9], cells[15] = f"base-{k}", f"final-{k}", f"pct-{k}"
    for key, v in changed.items():
        cells[int(key[1:])] = v
    return tuple(cells)


S = {}
s1, s2, s3, s4 = (study(k) for k in range(1, 5))
ok(nums(R.assign(S, "x", "s", [s1, s2, s3, s4], "d")) == ["0001", "0002", "0003", "0004"], "four rows of one study")
# the manager deletes the last row and adds another row of the same study in one step
R.retire(S, ["x.s.0004"], "d")
s5 = study(5)
ok(nums(R.assign(S, "x", "s", [s1, s2, s3, s5], "d")) == ["0001", "0002", "0003", "0005"], "a row added in the step that deletes its look-alike does not get the deleted id")
# the manager deletes the second-last row, corrects the last one and adds a row
S = {}
R.assign(S, "x", "s", [s1, s2, s3, s4], "d")
R.retire(S, ["x.s.0003"], "d")
s4c = study(4, c20="corrected")
R.correct(S, "x.s.0004", s4c)
ok(nums(R.assign(S, "x", "s", [s1, s2, s4c, s5], "d")) == ["0001", "0002", "0004", "0005"], "delete, correct and add in one step: the corrected row keeps its id, nobody takes the deleted one")
ok(R.correct(S, "x.s.0003", s3) is False, "a retired id cannot be corrected back to life")
# by hand, with no help from the manager: two candidates that are equally close get new ids, not each other's
S = {}
R.assign(S, "x", "s", [s1, s2, s3, s4], "d")
a2, a3 = study(2, c20="typo fixed"), study(3, c20="typo fixed")
ok(nums(R.assign(S, "x", "s", [s1, a2, a3, s4], "d")) == ["0001", "0002", "0003", "0004"], "two neighbouring rows corrected by hand keep their ids: each is closest to its own")
twin_a, twin_b = study(7, c20="x"), study(7, c20="y")          # equally close to a missing row study(7)
S = {}
R.assign(S, "x", "s", [s1, study(7), s4], "d")
got2 = nums(R.assign(S, "x", "s", [s1, twin_a, twin_b, s4], "d"))
ok(got2[0] == "0001" and got2[3] == "0003" and "0002" not in got2, "when two rows are equally close to a missing one, neither inherits its id")
# one heavily rewritten row does not cost its neighbours their ids
S = {}
R.assign(S, "x", "s", [s1, s2, s3, s4], "d")
heavy = tuple(f"rewritten-{i}" for i in range(29))
ok(nums(R.assign(S, "x", "s", [s1, study(2, c20="fix"), heavy, s4], "d")) == ["0001", "0002", "0005", "0004"], "a rewritten row gets a new id; the corrected row beside it keeps its own")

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

# ---- a retirement that was never committed is undone when the row is back
L2 = {}
p1, p2, p3 = row("p1"), row("p2"), row("p3")
ok(nums(R.assign(L2, "x", "table", [p1, p2, p3], "d1")) == ["0001", "0002", "0003"], "three rows")
committed = frozenset(e["row_id"] for e in L2["x.table."])
R.assign(L2, "x", "table", [p1, p3], "d2", revivable=committed)                       # a build while the row was missing
ok(nums(R.assign(L2, "x", "table", [p1, p2, p3], "d3", revivable=committed)) == ["0001", "0002", "0003"],
   "a row retired by a build that was not committed takes its id again")
ok(all(e["status"] == "active" and not e["retired"] for e in L2["x.table."]), "...and is active, with no retirement date")
R.assign(L2, "x", "table", [p1, p3], "d4")
ok(nums(R.assign(L2, "x", "table", [p1, p2, p3], "d5", revivable=frozenset(["x.table.0001", "x.table.0003"]))) == ["0001", "0004", "0003"],
   "a row whose retirement is in the last commit never gets its id back")
print(f"row id checks: all {n} passed")
