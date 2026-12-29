#!/usr/bin/env python3
"""The inclusion rules of the database, as text added to the three literature skills.

The skills (pipeline, screening, extraction) belong to the user's Claude account; Claude Code
downloads them and never uploads a change, so editing the downloaded copy does not last. For the
sessions the manager starts, it therefore makes its own copy of each skill at start, taken from
the copy that is current on this Mac, and adds the rules below at the end. The account's skills
are not changed by this.

`prepare(dest)` writes the copies under <dest>/.claude/skills/ (the layout Claude Code loads
from a folder given with --add-dir) and returns the names it could prepare.
"""
import glob, os, re, shutil

PIPELINE, SCREENING, EXTRACTION = "pipeline", "screening", "extraction"       # the three roles
# The names the three skills have had, newest first. The newest set carries the rules below in
# the account itself (and its pipeline calls the screening and extraction skills of the same
# set); the older set is the one without them. A set is used only when all three are on this Mac.
SETS = (
    {PIPELINE: "laboratory-interference-pipeline-v2", SCREENING: "laboratory-interference-screening-combined-v3",
     EXTRACTION: "laboratory-interference-pdf-extraction-v3"},
    {PIPELINE: "laboratory-interference-pipeline", SCREENING: "laboratory-interference-screening-combined-v2",
     EXTRACTION: "laboratory-interference-pdf-extraction-v2"},
)
ROLES = (PIPELINE, SCREENING, EXTRACTION)
MARK = "<!-- inclusion rules of the EFLM Laboratory Error Database, added by its manager -->"
# a mark of its own: the newest skills of the account hold the rules above, but not this one yet
SCOPE_MARK = "<!-- scope rule of the EFLM Laboratory Error Database, added by its manager -->"

# The scope, in one wording for everything that searches or extracts: the skills, the instructions of
# a research session (server.py) and of a literature screening (discovery.py).
SCOPE_RULE = """- A true change of the level in the patient is out of scope (criterion 10). The database holds causes
  of a WRONG RESULT. When a drug, a disease or the body itself really changes the level in the patient
  and the laboratory measures that level correctly, there is no laboratory error, however large the
  change is. Out of scope for that reason:
  - the analyte itself given as a treatment (cortisol is given and the cortisol is high);
  - a drug, a diet, a drink or a hormone that changes the level of the analyte in the body (insulin lowers
    the glucose; a thiazide, an ACE inhibitor or tirzepatide raises the serum lithium; alcohol raises
    the lactate; a herb changes the clearance of digoxin);
  - a disease, a poisoning, body temperature, exercise, the menstrual cycle and other physiological
    variation.
- In scope stays everything that makes the result wrong in the specimen or in the assay:
  - every effect shown in vitro (spiking, mixing, added substances);
  - intravenous fluids and electrolytes: a result that is too high because the infused fluid contains the
    analyte, or too low because it dilutes the blood or binds the analyte, whether the sample was
    contaminated, drawn from the line or the infusion arm, or drawn during or soon after the infusion;
  - additives and contamination, such as K-EDTA carried over into another tube (potassium high, calcium low);
  - a drug, metabolite or antibody in the patient's blood that disturbs the assay or its reagents
    (canrenone in a digoxin immunoassay, daptomycin or rivaroxaban in a prothrombin time reagent,
    hydroxocobalamin in CO-oximetry);
  - errors of collection and handling: sampling time after a dose, tourniquet and fist clenching,
    hemolysis, wrong tube, delay, storage temperature.
- When the article does not settle whether the patient's level or the measurement changed, keep the
  row and say so in Notes."""

SCOPE = {
    SCREENING: f"""
## Scope rule of the database (it overrides the text above where it differs)

{SCOPE_RULE}
- Exclude such records with the reason "out of scope", also when the interferent asked for is
  known only for such an effect. Search for its interference with the measurement all the same; if there
  is none, the shortlist is empty, and that is a complete and correct result.
""",
    EXTRACTION: f"""
## Scope rule of the database (it overrides the text above where it differs)

{SCOPE_RULE}
- Do not write a row for a true change, not even with a remark in Notes that it is no assay
  interference: a row that needs this remark does not belong in the table. An article that holds nothing
  else gives no row; name it in the extraction summary with the reason "out of scope".
""",
    PIPELINE: f"""
## Scope rule of the database (it overrides the text above where it differs)

{SCOPE_RULE}
- Pass this rule to the screening and to the extraction. It holds also when the analyte and the
  interferent asked for are a known drug interaction or physiological effect: the question is then
  only whether the interferent disturbs the measurement or the specimen. When no article shows that,
  finish the run as one without an eligible article, and say in the report that the known effect is
  a true change of the level and therefore out of scope.
""",
}

RULES = {
    SCREENING: """
## Inclusion rules of the database (they override the text above where it differs)

The records found here feed a database with fixed inclusion criteria. Apply them at screening,
so that nothing is downloaded and extracted only to be rejected later.

- **Human specimens only (database criterion 21).** Include a record only when the measured
  specimen is human. Exclude animal studies (rat serum, canine plasma, equine arterial blood, a
  veterinary cohort) and keep them off the DOI list. A reagent or an interferent of animal
  origin (rabbit thromboplastin, ovine Fab fragments, bovine albumin, porcine heparin) does not
  make a study an animal study: what counts is where the measured specimen came from.
- **Out of scope (criterion 10).** Exclude what is not analytical interference or pre-analytical
  error for this analyte (clinical disease, therapy effect, physiology only).
- **Wrong analyte (criterion 4).** Exclude a record that measures a different quantity than the
  analyte asked for (oxyhaemoglobin fraction when oxygen saturation was asked for, aPTT when INR
  was asked for). If in doubt, keep the record and say so in its note.
- **Retracted (criterion 16).** Exclude a record marked as retracted in PubMed or carrying a
  retraction notice in Crossref.
- Write the reason of every excluded record in the screening log with one of these words:
  animal study, out of scope, wrong analyte, retracted, duplicate record, no abstract and
  off-topic title.
""",
    EXTRACTION: """
## Inclusion rules of the database (they override the text above where it differs)

The table written here is imported into a database with fixed inclusion criteria. A row that
breaks them is rejected there, so do not write it.

### Rows that must not be written
1. **Human specimens only (criterion 21).** Do not extract a result measured in an animal
   specimen. A reagent or interferent of animal origin does not count.
2. **The specimen of the analyte (criterion 22).** When the specimen the analyte is defined for
   is given (for example "arterial blood", "serum"), extract a result measured in another matrix
   or vessel only when that difference is itself the interference studied.
3. **The analyte asked for (criterion 4).** Do not extract a result for a different quantity,
   even when the same paper reports it (PT in seconds is not an INR; oxyhaemoglobin fraction is
   not oxygen saturation).
4. **One row is one measured result (criterion 11).** Do not write the comparator or control arm
   of a study as a row of its own with a direction. Its value is the baseline of the rows it is
   compared with.
5. **One measurement, one row (criteria 8 and 12).** Do not write the same measurement twice,
   neither with other words nor under a second interferent.
6. **Evidence (criterion 3).** Do not write a row with no direction, no change, no magnitude, no
   concentration, no platform and no analyzer.
7. **Primary measurements (criteria 18 and 19).** Where the article only repeats a value from
   another publication, begin Notes with "Secondary citation:" and name that publication. Where
   a value is a simulation, a model prediction or a calculated example, begin Notes with
   "Modelled value:".

### How some columns are written
- **Absolute change (calculated) / (as reported):** one signed number followed by its unit and
  nothing before the number: "-0.05 pH units", "+0.52 kPa", "+12 ng/L". A range, a rate ("per
  degree C"), limits of agreement or several values go into "Magnitude of change (verbatim from
  source)". Use a decimal point.
- **Direction of effect** agrees with the sign of the percent change (criterion 14). When the
  source's wording contradicts its numbers, keep the numbers and explain in Notes.
- **Percentage change (calculated)** and **(as reported):** when they differ by more than
  rounding (criterion 15), keep both and say in Notes what the calculated one was derived from.
- **Clinical significance vs user APS** begins with "Significant" when the absolute value of the
  percent change is greater than the user APS and with "Not significant" when it is not, and
  names the number compared: "Significant - +20.0% (calculated) exceeds user APS 3%". Where no
  percent change can be computed, begin with "Not computable". The study's own verdict belongs
  in "Significant-bias threshold" and "Direction (study criterion)" (criterion 17).
- **Citation, Full reference (from PDF) and doi** of a row describe the same article (criterion
  13). Take the DOI from the article's own first page, not from its reference list, and write
  it without spaces even when the PDF text layer breaks it.

### Pre-check
After the table is written, when the session was told the path of the database's pre-check
(`screen_table.py`), run it on the table and read its whole output. It changes nothing. For
every row it lists, go back to the PDF: correct the row if the PDF supports a correction, remove
it if it breaks a rule above, otherwise leave it. Never change a value to make the list shorter.
Put its final summary into the extraction summary.
""",
    PIPELINE: """
## Inclusion rules of the database (they override the text above where it differs)

- Pass to the screening and to the extraction: "human specimens only", the specimen the analyte
  is defined for when one was given, and the path of the database's pre-check when one was
  given.
- Before the DOI list is made, remove records excluded as animal study, out of scope, wrong
  analyte or retracted, and record the count per reason in the screening stage of the
  parameters ("excluded_by_reason").
- After the extraction, run the pre-check of the database on the extraction table (see the
  extraction skill), record its result in the parameters under stages.extraction.precheck
  (rows, would_be_rejected, pointed_out) and add a section "Pre-check against the inclusion
  criteria" to the report, with its summary and every row that remains listed and why it was
  kept.
- Never extract a result measured in an animal specimen and never put an animal study on the
  DOI list. The pre-check never changes a file; correct a row only from its PDF.
""",
}


def find_skill(name):
    """The folder of the account's (or the user's own) skill of this name on this Mac, newest first."""
    home = os.path.expanduser("~")
    # in this order: the copies Claude Code keeps in step with the account, then copies that
    # desktop sessions unpacked; within one kind the newest
    for pat in (os.path.join(home, ".claude", "skills", "synced", "*", name),
                os.path.join(home, ".claude", "plugins", "synced", "*", name, "skills", name),
                os.path.join(home, "Library", "Application Support", "Claude", "local-agent-mode-sessions", "*", "*", "rpm", "*", "skills", name)):
        found = [p for p in glob.glob(pat) if os.path.isfile(os.path.join(p, "SKILL.md"))]
        if found:
            return max(found, key=lambda p: os.path.getmtime(os.path.join(p, "SKILL.md")))
    return None


def personal_copy(name):
    """A skill of the same name in the user's own ~/.claude/skills: Claude Code would load that
    one under the plain name, not the manager's copy."""
    return os.path.isfile(os.path.join(os.path.expanduser("~"), ".claude", "skills", name, "SKILL.md"))


def role_of(name):
    return next((r for s in SETS for r in ROLES if s[r] == name), None)


def current():
    """The names of the newest set of the three skills that is complete on this Mac, as
    {role: name}; None when no set is complete. A skill counts whether it comes from the account
    or is the user's own copy in ~/.claude/skills."""
    return next((s for s in SETS if all(find_skill(s[r]) or personal_copy(s[r]) for r in ROLES)), None)


def session_name(name):
    """The name under which a session that did not get the manager's copy finds this skill: the
    plain name for the user's own copy, <name>:<name> for the copy of the account (Claude Code
    lists an account skill under its own name as namespace)."""
    return name if personal_copy(name) else f"{name}:{name}"


def patched(name, text):
    """The skill's text with the database's rules added (each once)."""
    role = role_of(name)
    if MARK not in text:
        text = with_rules(role, text)
    return text if SCOPE_MARK in text else text.rstrip() + "\n\n" + SCOPE_MARK + "\n" + SCOPE[role].strip() + "\n"


def with_rules(role, text):
    if role == SCREENING:
        # the one sentence of the skill that says the opposite of the database
        text = re.sub(r"in human or animal(\s+)blood/specimens", r"in human\1blood/specimens (animal studies are excluded)", text)
    return text.rstrip() + "\n\n" + MARK + "\n" + RULES[role].strip() + "\n"


SHARED = ("references", "scripts", "assets")


def shared_files(name):
    """The folder with the reference files and scripts a skill reads. The later versions of the
    screening and the extraction skill hold only their SKILL.md and use the files of the first version,
    which they look for next to themselves and then in places a session of the manager does not
    have. None when the skill has its own files, or when the first version is not on this Mac."""
    src, first = find_skill(name), re.sub(r"-v\d+$", "", name)
    if not src or first == name or os.path.isdir(os.path.join(src, "references")):
        return None
    found = find_skill(first)
    return found if found and os.path.isdir(os.path.join(found, "references")) else None


def prepare(dest):
    """Write the three skills of the newest complete set, with the rules added where they are not
    in the text yet, under <dest>/.claude/skills/. Returns the names prepared, the pipeline
    first; nothing when no set is complete on this Mac."""
    done = []
    base = os.path.join(dest, ".claude", "skills")
    for s in SETS:                                   # never leave the copy of an earlier start, or of another set, behind
        for name in s.values():
            out = os.path.join(base, name)
            if os.path.isdir(out) and not os.path.islink(out):
                shutil.rmtree(out)
    use = current()
    for name in ([use[r] for r in ROLES] if use else []):
        out = os.path.join(base, name)
        src = find_skill(name)
        if not src or os.path.realpath(src) == os.path.realpath(out):
            continue
        shutil.copytree(src, out, ignore=shutil.ignore_patterns(".DS_Store", "__pycache__"))
        path = os.path.join(out, "SKILL.md")
        text = open(path, encoding="utf-8").read()
        open(path, "w", encoding="utf-8").write(patched(name, text))
        shared = shared_files(name)
        for part in SHARED if shared else ():
            if os.path.isdir(os.path.join(shared, part)) and not os.path.exists(os.path.join(out, part)):
                shutil.copytree(os.path.join(shared, part), os.path.join(out, part), ignore=shutil.ignore_patterns(".DS_Store", "__pycache__"))
        done.append(name)
    return done


if __name__ == "__main__":
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/Desktop/EFLM skills with inclusion rules")
    if os.path.exists(os.path.join(target, ".claude")):
        sys.exit(f"{target} already holds a .claude folder; choose an empty folder, nothing was written")
    names = prepare(target)
    for name in names:                       # for uploading by hand: plain folders, not the hidden layout Claude Code loads
        final = os.path.join(target, name)
        if os.path.isdir(final):
            shutil.rmtree(final)
        shutil.move(os.path.join(target, ".claude", "skills", name), final)
    for d in (os.path.join(target, ".claude", "skills"), os.path.join(target, ".claude")):
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)                      # only the two folders made above, and only when empty
    print("prepared in", target, ":", ", ".join(names) or "no skill found on this Mac")
