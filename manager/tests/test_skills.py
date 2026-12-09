#!/usr/bin/env python3
"""The manager's copy of the three literature skills (manager/skill_rules.py): which set of
names is used, that sets are never mixed, and that the rules are added once."""
import os, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import skill_rules as S  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


def install(home, name, text):
    d = os.path.join(home, ".claude", "skills", "synced", "acct", name)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8").write(text)


def read(dest, name):
    return open(os.path.join(dest, ".claude", "skills", name, "SKILL.md"), encoding="utf-8").read()


NEW, OLD = S.SETS[0], S.SETS[-1]
real = os.environ.get("HOME")
try:
    with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as dest:
        os.environ["HOME"] = home
        ok(S.current() is None and S.prepare(dest) == [], "with no skill on this Mac nothing is prepared")
        for role in S.ROLES:
            install(home, OLD[role], f"---\nname: {OLD[role]}\n---\nin human or animal blood/specimens\n")
        ok(S.current() == OLD, "the older set is used while it is the only complete one")
        done = S.prepare(dest)
        ok(done == [OLD[r] for r in S.ROLES], "the three skills are prepared, the pipeline first")
        text = read(dest, OLD[S.SCREENING])
        ok(text.count(S.MARK) == 1 and "animal studies are excluded" in text and "Human specimens only" in text,
           "the rules are added to a skill that does not hold them")
        ok(S.MARK in read(dest, OLD[S.PIPELINE]) and "Pre-check" in read(dest, OLD[S.PIPELINE]), "each skill gets the rules of its own role")
        install(home, NEW[S.PIPELINE], "new pipeline\n")
        install(home, NEW[S.SCREENING], "new screening\n\n" + S.MARK + "\nrules of the account\n")
        ok(S.current() == OLD, "an incomplete newer set is not used: sets are never mixed")
        install(home, NEW[S.EXTRACTION], "new extraction\n")
        ok(S.current() == NEW, "the newer set is used once all three are on this Mac")
        done = S.prepare(dest)
        ok(done == [NEW[r] for r in S.ROLES], "the newer set is prepared")
        ok(not os.path.exists(os.path.join(dest, ".claude", "skills", OLD[S.PIPELINE])), "the copy of the other set is not left behind")
        ok(read(dest, NEW[S.SCREENING]).count(S.MARK) == 1 and "rules of the account" in read(dest, NEW[S.SCREENING]),
           "a skill that already holds the rules is copied as it is")
        ok(read(dest, NEW[S.EXTRACTION]).count(S.MARK) == 1, "a skill of the newer set without the rules still gets them")
        ok(S.role_of(NEW[S.EXTRACTION]) == S.EXTRACTION and S.role_of("something-else") is None, "a name is matched to its role")
        ok(len({name for s in S.SETS for name in s.values()}) == 6, "no name belongs to two sets")
finally:
    os.environ["HOME"] = real
print(f"skill checks: all {n} passed")
