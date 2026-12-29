# -*- coding: utf-8 -*-
"""Rules that read a value out of the prose of an evidence cell: a DOI, the verdict written
against the APS, an absolute change with its unit. The build (build_dataset.py) and the
inclusion screening (screening.py) use the same rules, so they cannot drift apart.

Nothing here changes a source cell or guesses a value: a cell that cannot be read with
certainty yields None."""
import re

# ------------------------------------------------------------------------------ PubMed ID
PMID_RE = re.compile(r"PMID[\s_:]*(\d{6,8})", re.I)


def find_pmid(*texts):
    """The PubMed ID the texts name, or None. Source files carry the PubMed ID of their article in
    their name, and a citation may name several files (the article and one it cites), so when
    the texts name more than one PubMed ID none of them is taken: which one is the row's own
    article cannot be read with certainty."""
    found = []
    for t in texts:
        for n in PMID_RE.findall(t or ""):
            if n not in found:
                found.append(n)
    return found[0] if len(found) == 1 else None


def correction_for(corrections, doi, *texts):
    """The row of meta/identifier_corrections.csv for this DOI, or None. A correction whose
    printed DOI is only the first part of a DOI (a DOI broken by the PDF text layer, the stem of a
    supplement) names in `only_where` a text the reference of the row must contain, so that it
    never reaches another article with the same stem."""
    c = corrections.get((doi or "").lower())
    if not c:
        return None
    need = (c.get("only_where") or "").strip().lower()
    if need and need not in " ".join(t or "" for t in texts).lower():
        return None
    return c


# ------------------------------------------------------------------------------ DOI
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s,;\"'\]\u201c\u201d\u2018\u2019]+")


def find_doi(*texts):
    """The first DOI in the texts, whole. A DOI may itself contain parentheses, as in
    10.1016/S0379-0738(03)00011-2, so a closing parenthesis ends it only when it has no opening
    partner inside the DOI: the one that closes "(doi: ...)" around it."""
    for t in texts:
        m = DOI_RE.search(t or "")
        if not m:
            continue
        doi, opened = m.group(0), []
        for i, ch in enumerate(doi):
            if ch == "(":
                opened.append(i)
            elif ch == ")":
                if not opened:                 # closes something that opened before the DOI
                    doi = doi[:i]
                    break
                opened.pop()
        else:
            if opened:                         # "10.1000/abc(accessed 2020)": text in brackets after the DOI
                doi = doi[:opened[0]]
        if doi.endswith(">") and "<" not in doi:
            doi = doi[:-1]
        return doi.rstrip(".,;") or None
    return None


# ------------------------------------------------------------------------------ APS verdict
_NEGATED = re.compile(r"\b(?:(?:does|do|did|would|will|can|could)\s+)?(?:not|never)\s+exceed(?:s|ed|ing)?\b|n't\s+exceed(?:s|ed|ing)?\b"
                      r"|\b(?:cannot|can\s*not|not|never)\s+(?:be\s+)?within\b", re.I)
_EXCEED = re.compile(r"\bexceed(?:s|ed|ing)?\b", re.I)
_WITHIN = re.compile(r"\bwithin\b", re.I)


def aps_verdict(t):
    """The verdict the extraction wrote, read from its prose: exceeds, within, not_computable,
    not_reported or other. A record of what was written, never the rule that decides.

    The texts open with the verdict itself, "Significant" or "Not significant", and that
    opening is the verdict: the rest of the sentence often mentions another limit ("exceeded the
    study's own limit", "analysis required within 15 min") or a second condition. Only a text
    without that opening is read by its words, where "does not exceed" is not "exceeds" and
    "cannot be within" is not "within"."""
    t = t or ""
    lead = re.match(r"\s*(not\s+)?significant\b(?!\s+effect\s+cannot)", t, re.I)
    if lead:
        # the opening is the author's call, but it is a verdict against the APS only when the
        # sentence does not say that no change could be computed, or that it is the study's own call
        # ... unless it goes on to state the APS verdict in so many words ("therefore exceeds user APS")
        if re.search(r"(?:exceed\w*|within)\s+(?:the\s+)?user\s+aps", t, re.I):
            return "within" if lead.group(1) else "exceeds"
        if re.search(r"cannot be applied|no quantitative|not (?:comput|calculable|quantifiable|derivable)", t, re.I):
            return "not_computable"
        if re.search(r"\bper (?:the )?study\b|\bstudy'?s own\b|\bby (?:the )?study\b|\(qualitative\)", t, re.I):
            return "other"
        return "within" if lead.group(1) else "exceeds"
    if re.match(r"\s*(?:not\s+)?significant\s+effect\s+cannot", t, re.I):
        return "other"                               # "Significant effect cannot be confirmed or excluded"
    if re.match(r"\s*(?:not determinable|undetermined|indeterminate|cannot be judged|cannot apply|no call)", t, re.I):
        return "not_computable" if not re.match(r"\s*no call", t, re.I) else "other"
    if re.match(r"\s*(?:not comput|cannot be calc|not calculable|no quantitative)", t, re.I):
        return "not_computable"
    plain = _NEGATED.sub(" ", t)
    ex, wi = _EXCEED.search(plain), _WITHIN.search(plain)
    if ex and wi:
        return "exceeds" if ex.start() < wi.start() else "within"
    if ex:
        return "exceeds"
    if wi:
        return "within"
    if re.search(r"not comput|cannot be calc|no quantitative|not calculable", t, re.I):
        return "not_computable"
    if t.strip().lower().startswith("not reported"):
        return "not_reported"
    return "other"


# ------------------------------------------------------------------------------ absolute change
# The unit written after an absolute change, read into one spelling per unit. Only identities
# are merged (ug/L is ng/mL, pg/mL is ng/L, mEq/L of a monovalent ion is mmol/L, torr is mmHg);
# nothing is converted. A unit that is not listed stays unrecognised (None), and such a row
# cannot be judged against an absolute APS. The names are parquet_export.ABS_UNIT_NAMES.
ABS_UNITS = [
    (r"ph(?:\s*units?)?+", "pH"),
    # a percentage that is itself the quantity (COHb, saturation), never "% of baseline" or "%/h"
    (r"(?:co-?hb\s*)?%\s*(?:-?\s*points?|co-?hb|hbco|of\s+t(?:otal\s+)?hb)?(?:\s*points?)?(?=\s*(?:$|[(\[;,.]|decrease|increase|lower|higher|fall|rise|co\b|saturation))|(?:co-?hb\s*)?%\s*(?:co-?hb|hbco)\b|percentage\s*points?(?!\s+of\b)", "%"),
    (r"(?:mm\s*hg|torr)", "mmHg"),
    (r"kpa", "kPa"),
    (r"(?:mmol|meq)\s*/\s*l(?:iter|itre)?", "mmol/L"),
    (r"nmol\s*/\s*l(?:iter|itre)?|pmol(?:e)?\s*/\s*ml", "nmol/L"),
    (r"(?:ng\s*/\s*ml|ng\s*ml\s*-1|(?:ug|µg|μg|mcg|microgram)\s*/\s*l(?:iter|itre)?)", "ng/mL"),
    (r"(?:ng\s*/\s*l(?:iter|itre)?|pg\s*/\s*ml)", "ng/L"),
    (r"inr(?:\s*units?)?+", "INR"),
    (r"(?:seconds|second|secs|sec|s)", "s"),
]
_ABS = re.compile(r"\s*([-+]?)\s*(\d+(?:[.,]\d+)?)(.*)", re.S)
_DOWN = re.compile(r"\b(decrease[ds]?|lower(?!\s+(?:limit|bound|range|ri\b|reference|end))|fall|fell|drop(?:ped)?|reduction|reduced)\b", re.I)
_UP = re.compile(r"\b(increase[ds]?|higher|rise|rose|gain)\b", re.I)


def absolute_change(v, unitless=None):
    """(number, unit) from a cell such as "+0.12 INR", "-0.05 pH units (venous - arterial)" or
    "+2.40 % (COHb percentage points)".

    (None, None) when the cell does not hold one change: no leading number, a range
    ("-0.2 to 0.4", "0.5-1.2"), several values ("-0.01 (30m) / -0.02 (60m)", "+0.2 at the lower
    limit; +0.4 at the upper"), a rate ("-0.35 s per degree C"), a thousands separator or an
    exponent. (number, None) when the unit is not one of the recognised ones. An unsigned number
    followed by "decrease" is negative. What stands in brackets after the number (a spread, a
    confidence interval, a remark) is not part of the value.

    `unitless` names the unit of a bare number, for an analyte that has only one (a pH): "0.03"
    and "0.03 (arterial - venous)" are then that unit. Without it a bare number has no unit."""
    v = (v or "").strip().replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    if not v or re.match(r"(?i)not (reported|comput|calcul|applic|stated)", v):
        return None, None
    m = _ABS.match(v)
    if not m:
        return None, None
    sign, digits, rest = m.groups()
    if "," in digits and len(digits.split(",")[1]) == 3:        # 1,234: thousands or decimal, cannot be told
        return None, None
    if re.match(r"\s*(?:[eE][-+]?\d|[.,]\d|\s*(?:to|-|/)\s*[-+]?\d|,\s*[-+]?\d|\s+\d)", rest):   # exponent, 1,234.5, a range, a list, "1 234"
        return None, None
    try:
        n = float(sign + digits.replace(",", "."))
    except ValueError:
        return None, None
    if not -1e9 < n < 1e9:
        return None, None
    text = rest.strip().lower()
    text = re.sub(r"^(?:\+/-|\u00b1)\s*\d+(?:\.\d+)?\s*", "", text)       # "-3 +/- 5 mm Hg": the unit follows the spread
    # the unit stands right after the number, inside a bracket ("+0.12 (INR)"), or after a
    # bracket that holds a spread or an interval ("-0.35 (0.50) INR units", "0.04 (-0.01 to 0.08) mmol/L")
    unit, tail = None, text
    for candidate in (text, text.lstrip("( "), re.sub(r"^\s*[(\[][^)\]]*[)\]]\s*", "", text)):
        for pattern, name in ABS_UNITS:
            u = re.match(r"(?:" + pattern + r")(?![a-z/])(?!\.[a-z])", candidate)
            if u:
                unit, tail = name, candidate[u.end():]
                break
        if unit:
            break
    # judged on what stands outside brackets, up to the next clause
    if re.match(r"\s*/", tail) or (unit is None and (re.match(r"[a-z\u00b5\u03bc%][a-z\u00b5\u03bc% ]{0,20}/\s*\d", text)
                                                       or re.match(r"[a-z\u00b5\u03bc%]+\s*/\s*[a-z\u00b5\u03bc]+\s*/", text))):
        return None, None                            # a rate: "0.01 pH units/10 min", "0.9 mEq/4 h"
    outside = re.sub(r"[(\[][^)\]]*[)\]]", " ", tail)
    clause, _, more = outside.partition(";")
    head = clause[:40] if len(clause) <= 40 else re.sub(r"\w+$", "", clause[:40])
    # a rate ("per degree"), a range, or a second value after a slash ("/ -0.02"); "after 30/60 min" is neither
    if re.search(r"\bper\b|/\s*[-+]\s*\d|\s/\s+\d", head) or re.match(r"\s*(?:/|(?:to|-)\s*[-+]?\d)", head):
        return None, None
    if re.match(r"\s*[-+]?\s*\d", more):                                         # "...; 0.4 mmol/L at the upper limit": a second value
        return None, None
    if not sign and _DOWN.match(head.strip()) and not _UP.search(head):
        n = -n
    if unit is None and unitless and re.fullmatch(r"\s*(?:[(\[;,.].*)?", text, re.S):
        unit = unitless                              # a bare number of an analyte with a single unit
    return n, unit


# ------------------------------------------------------------------------------ row-level rules
# Shared by the inclusion screening (screening.py) and the content report (check_content.py).
import unicodedata


def plain(s):
    """Letters and digits only, without accents, lower case: for comparing names and references."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", s.replace("ß", "ss")).strip()


def squash(s):
    return re.sub(r"\s+", " ", (s or "").replace("−", "-")).strip().lower()


def percent(v):
    """A numeric percent change as the build reads it, else None."""
    v = (v or "").strip().replace("−", "-").replace(",", ".").rstrip("%").strip()
    try:
        f = float(v)
    except ValueError:
        return None
    return f if -1e6 < f < 1e6 else None


def lead_number(v):
    m = re.search(r"[-+]?\d+(?:[.,]\d+)?", (v or "").replace("−", "-"))
    return float(m.group(0).replace(",", ".")) if m else None


_NOT_STATED = re.compile(r"(?i)^\s*(not (reported|stated|specified|comput|calcul|applicable)|none\b|n/?a\b|$)")
_ARROWS = {"↑": "up", "↓": "down", "↔": "none"}


def direction_word(v):
    """up / down / none from a direction cell (an arrow or a word), else None."""
    v = (v or "").strip()
    if v[:1] in _ARROWS:
        return _ARROWS[v[:1]]
    w = v.lower()
    return w if w in ("up", "down", "none") else None


_COMPARATOR = re.compile(r"(?i)\bcomparator\b|\bcontrol (?:arm|group|sample|tube|condition)\b|\bnegative control\b|\breference (?:arm|condition|tube)\b")


def comparator_arm(interferent):
    """The phrase that says the Interferent cell describes a comparator or control arm, else None."""
    m = _COMPARATOR.search(interferent or "")
    return m.group(0) if m else None


def direction_conflict(direction, pct):
    """True when the sign of the percent change contradicts the stated direction."""
    d = direction_word(direction)
    return pct is not None and ((d == "up" and pct < 0) or (d == "down" and pct > 0))


def change_conflict(calculated, reported):
    """True when the calculated and the reported percent change differ in sign or clearly in size."""
    if calculated is None or reported is None:
        return False
    return calculated * reported < 0 or abs(calculated - reported) > max(1.0, 0.25 * max(abs(calculated), abs(reported)))


_SECONDARY = re.compile(r"(?i)\b(?:as cited (?:in|by)|cited in|cited from|secondary (?:citation|source|reference)|quoted from|"
                        r"(?:taken|reproduced|data) from (?:a|the) (?:review|textbook|compilation|earlier (?:study|report))|"
                        r"(?:narrative|systematic|literature) review|review article|not the primary (?:study|source))\b")
# "simulated" alone is not enough: an interference simulated in the laboratory (froth made by
# shaking, haemolysis by freezing) is a real measurement
_MODELLED = re.compile(r"(?i)\b(?:in silico|computer simulation|simulation (?:study|model)|model-predicted|"
                       r"modell?ed (?:value|data|estimate|result)s?|theoretical (?:value|calculation|estimate|example)|"
                       r"predicted (?:value|change|bias)|worked example)\b")


def secondary_source(*texts):
    """The phrase that says the value was taken over from another publication, else None."""
    m = _SECONDARY.search(" ".join(t or "" for t in texts))
    return m.group(0) if m else None


def modelled_value(*texts):
    """The phrase that says the value is a simulation or a calculation, not a measurement, else None."""
    m = _MODELLED.search(" ".join(t or "" for t in texts))
    return m.group(0) if m else None


# A true change of the level: the patient's blood really held more or less of the analyte and the
# laboratory measured that correctly, so there is no error. Such rows usually say so themselves.
_TRUE_CHANGE = re.compile(
    r"(?i)\bin[- ]vivo\s+(?:\([\w ,/-]+\)\s+)?(?:drug|pharmacokinetic|physiological|biological)\s+(?:\([\w /-]+\)\s+)?(?:effect|interaction|variation|change)|"
    r"\b(?:raises|lowers|increases|decreases|reduces|changes)\s+the\s+true\b|\btrue metabolic (?:acidosis|alkalosis)\b")
_NOT_AN_ERROR = re.compile(
    r"(?i)\b(?:not|rather than)\s+(?:an?\s+)?(?:in[- ]vitro\s+)?(?:assay|analytical|measurement|specimen|laboratory|optical)\s+(?:interference|contamination|art[ei]fact|error)s?\b(?!\s+(?:experiment|study|studies|test))|"
    r"\bnot\s+an?\s+interference\s+with\s+the\s+(?:[\w-]+\s+){0,2}(?:assay|measurement)")
_IN_THE_BODY = re.compile(r"(?i)\bin[- ]vivo\b|pharmacokinetic|\btrue\s+(?:serum|plasma|blood|metabolic|increase|rise|decrease|fall|change|elevation)|\bbiological(?:ly)?\b|physiolog\w+")
_ADDED = re.compile(r"(?i)\bspik(?:ed|ing)\b|\badded (?:in vitro|to (?:the )?(?:serum|plasma|blood|pool|aliquot|sample)s?)")
_PERHAPS_TRUE = re.compile(
    r"(?i)\bnot an? (?:analytical )?interference (?:experiment|measurement)|\bno analytical[- ]effect data|\bpharmacokinetic (?:recovery|interaction|effect|data)|"
    r"\beffect is (?:biological|physiological)|\b(?:is|as|reflects?) an? (?:true|genuine|real) (?:[\w-]+ )?(?:increase|rise|elevation|decrease|change|acidosis)")
_ABOUT_THE_ASSAY = re.compile(
    r"(?i)\bspik|in[- ]vitro|immunoassay|cross-?react|interferes|assay interf|ultrafilt|HPLC|LC-?MS|\btubes?\b|anticoag|hours? (?:after|post)|post-?dose|storage|"
    r"h(?:a)?emoly[sz](?:is|ed|ate)|\bfalse(?:ly)?\b|spurious|\bFab\b|fragments|DLIS|DLIF|metabolites? of")
_IN_PATIENTS = re.compile(r"(?i)\bcase (?:report|study|series)|\bhuman cases?\b|cohort|\btrial\b|\bin vivo\b|volunteers|balance study|cross-?over|\bpatients?\b|\binpatients?\b")


_OPINION = re.compile(r"(?i)\bauthors?\s+(?:argue|consider|believe|interpret|conclude|suggest)")

# fluids and electrolytes given by vein change the result of a sample taken meanwhile or soon after:
# that is an error of sampling the database is about, also when the sample was not drawn from the line
_INFUSED_FLUID = re.compile(r"(?i)^(?=.*(?:infus|intravenous|\bIV\b))(?=.*(?:fluid|crystalloid|saline|ringer|electrolyte|dextrose|glucose solution|potassium chloride|magnesium sul))")


def true_change(names, interferent, *texts):
    """Whether a row reports a true change of the analyte's level, not a wrong measurement:
    ("says so", phrase) when the row's own text says it, ("perhaps", phrase) when a person should look, else
    None. `names`: the names of the analyte; a study of patients who are given the analyte itself
    as a drug, with no word about the assay or the specimen, is one to look at. Fluids and
    electrolytes given by vein are in scope."""
    if _INFUSED_FLUID.search(" ".join((interferent or "").split())):
        return None
    text = " | ".join(t or "" for t in (interferent, *texts))
    m = _TRUE_CHANGE.search(text)
    if not m and not _ADDED.search(text) and _IN_THE_BODY.search(text):
        m = _NOT_AN_ERROR.search(text)
    if m:                                            # an opinion of the authors does not settle it
        return ("perhaps" if _OPINION.search(text) else "says so"), m.group(0)
    m = _PERHAPS_TRUE.search(text)
    names = [re.escape(n.strip()) for n in names if n and len(n.strip()) > 3]
    if not m and names and _IN_PATIENTS.search(text) and not _ABOUT_THE_ASSAY.search(text):
        m = re.search(r"(?i)\b(?:%s)\b(?:[\s(]+(?:carbonate|citrate|median|mean|oral|tablets?|of|at))*[\s(]+(?:doses?\b|\d[\d.,]*\s*(?:mg|g|m-?equiv\.?)\b)" % "|".join(names), text)
    return ("perhaps", m.group(0)) if m else None


_NOT_ABOUT_APS = re.compile(r"(?i)\bper (?:the )?study\b|\bstudy'?s own\b|\bby (?:the )?study\b|cannot be applied|no quantitative|"
                            r"not (?:comput|calculable|quantifiable|derivable)|\(qualitative\)")


def verdict_not_about_aps(text):
    """True when the verdict sentence states the study's own call, or says the APS cannot be
    applied numerically: such a sentence cannot contradict a percent change."""
    return bool(_NOT_ABOUT_APS.search(text or ""))


_FILE_WORDS = ("pmid", "et", "al", "and", "the", "study", "paper", "article", "full", "text", "suppl", "supplement", "file", "project",
               "abstract", "poster", "review", "letter", "figure", "table", "results", "background", "discussion", "methods",
               "conclusion", "conclusions", "summary", "introduction", "clinical", "hematology", "section", "page", "pages", "annex")


def cited_author(citation):
    """The surname in a citation file name such as PMID123_Eriksson_et_al_2005_Clin_Chem.pdf,
    or None when the name does not follow that pattern."""
    m = re.search(r"([^/\\]+)\.pdf", unicodedata.normalize("NFC", citation or ""), re.I)
    if not m:
        return None
    parts = [p for p in re.split(r"[_\s\-]+", m.group(1)) if p]
    for i, p in enumerate(parts):
        if re.fullmatch(r"(18|19|20)\d{2}[a-z]?", p):          # the year: the author stands before it
            before = [q for q in parts[:i] if re.fullmatch(r"[A-ZÀ-Þ][A-Za-zÀ-ɏ]{3,}", q) and q.lower() not in _FILE_WORDS]
            return before[0] if before else None
    return None


def author_missing(author, reference):
    """True when the author named in the citation file name does not occur in the full reference.
    Compared without spaces, hyphens or accents, and with ue/oe/ae read as u/o/a."""
    if not author or not reference:
        return False
    a, ref = plain(author).replace(" ", ""), plain(reference).replace(" ", "")
    loose = lambda t: t.replace("ue", "u").replace("oe", "o").replace("ae", "a")
    return not (a in ref or loose(a) in loose(ref))


def result_key(source, baseline, final, pct_text):
    """What identifies one measured result of one source: the first number of the baseline, of
    the final value, and the percent change. None when any of them is not stated."""
    texts = [squash(baseline), squash(final), squash(pct_text)]
    nums = tuple(lead_number(t) for t in texts)
    if not source or None in nums or any(_NOT_STATED.match(t) for t in texts):
        return None
    return (source,) + nums


# ----------------------------------------------------------------------------- cells a table must get right
DIRECTIONS = ("↑", "↓", "↔")
DIRECTION_COLUMNS = ("Direction of effect", "Direction (study criterion)", "Direction (user APS)")
APPRAISALS = ("appropriate", "partially appropriate", "inappropriate", "unclear")
APPRAISAL_COLUMN = "Study design appropriate?"
PERCENT_COLUMNS = ("Percentage change (as reported)", "Percentage change (calculated)")
_PLAIN_NUMBER = re.compile(r"[<>~≈±+\-−–]?\s*\d[\d.,\s]*%?")


def ambiguous_number(v):
    """Whether a percent cell is a number that can be read in two ways: the build takes a comma as
    the decimal mark, so "14,100 %" would become 14.1. One comma that is not followed by exactly
    three digits ("2,5 %") is plainly a decimal comma."""
    v = (v or "").strip()
    if "," not in v or not _PLAIN_NUMBER.fullmatch(v):
        return False
    digits = v.strip("<>~≈±+-−– %\t")
    return not re.fullmatch(r"\d+,(?:\d{1,2}|\d{4,})", digits)


def table_problems(header, rows):
    """What would make a table be read wrongly without anybody noticing: a row with too many or
    too few cells (its values stand in the wrong columns), a direction or an appraisal that is not
    one of the words the build knows, a percentage with a thousands separator.
    `rows`: the data rows (lists of cells), numbered from 1; blank rows are skipped but counted.
    Returns [{"row", "column" (None: the row as a whole), "value", "text"}]."""
    out, at = [], {c: i for i, c in enumerate(header)}

    def note(n, column, value, text):
        out.append({"row": n, "column": column, "value": value, "text": text})

    for n, r in enumerate(rows, 1):
        if not any((v or "").strip() for v in r):
            continue
        if len(r) != len(header):
            note(n, None, None, f"has {len(r)} cells instead of {len(header)}")
            continue
        for c in DIRECTION_COLUMNS:
            v = r[at[c]].strip() if c in at else ""
            if v and v not in DIRECTIONS and not v.lower().startswith("not reported"):
                note(n, c, r[at[c]], f"\"{c}\" is \"{v[:60]}\"; it must be ↑, ↓, ↔ or not reported")
        v = re.sub(r"\s+", " ", r[at[APPRAISAL_COLUMN]]).strip() if APPRAISAL_COLUMN in at else ""
        if v and v.lower() not in APPRAISALS and not v.lower().startswith("not reported"):
            note(n, APPRAISAL_COLUMN, r[at[APPRAISAL_COLUMN]], f"\"{APPRAISAL_COLUMN}\" is \"{v[:60]}\"; it must be Appropriate, Partially appropriate, Inappropriate, Unclear or not reported")
        for c in PERCENT_COLUMNS:
            if c in at and ambiguous_number(r[at[c]]):
                note(n, c, r[at[c]], f"\"{c}\" is \"{r[at[c]].strip()[:40]}\"; write the number without a thousands separator and with a decimal point")
    return out


def problem_lines(problems, limit=8):
    """The problems as text, one line per row, the first `limit` of them."""
    lines = [f"row {p['row']} {p['text']}" if p["column"] is None else f"row {p['row']}: {p['text']}" for p in problems[:limit]]
    return lines + ([f"... and {len(problems) - limit} more"] if len(problems) > limit else [])


def same_result_groups(entries):
    """Rows of one analyte that state the same result of the same source, whatever cause or table
    they stand under: possible repeats, for a person to judge. Each entry is (item, analyte,
    source, baseline, final, pct_text); the return value lists the groups of items that agree
    in result_key(). The content report and the note "also listed under" of the website both
    read this function, so they name the same rows."""
    groups = {}
    for item, analyte, source, baseline, final, pct_text in entries:
        key = result_key(source, baseline, final, pct_text)
        if key:
            groups.setdefault((analyte,) + key, []).append(item)
    return list(groups.values())


def result_source(doi, reference_full):
    """The source of a row as the comparison of results names it."""
    return (doi or "").lower() or plain(reference_full)[:160]


# ------------------------------------------------------------------------------ a change stated in words
_NO_STATEMENT = re.compile(r"(?i)^\s*(?:(?:not|none|no) (?:reported|stated|specified|given|comput\w*|calcul\w*|applicable|available)\b.*|n/?a\.?|[-\u2013\u2014.]*)\s*$", re.S)


def states_something(*cells):
    """True when at least one of the cells holds a statement of the source, not a note that the
    source reports nothing. "None of the samples changed" is a statement."""
    return any(not _NO_STATEMENT.match(c or "") for c in cells)


# ------------------------------------------------------------------------------ what exactly was measured
def measurand_variant(rule, cells):
    """The form of the analyte a row names (troponin I or T, an INR or a time in seconds), by the
    rule of the analyte in registry.VARIANTS, or "not_specified". The columns of the rule are read
    in order and the first that names a form decides; nothing is inferred from other fields."""
    for column in rule["columns"]:
        text = re.sub(r"\s+", " ", cells.get(column) or "")
        for label, rx in rule["forms"]:
            if re.search(rx, text, re.I):
                return label
    return "not_specified"


# ------------------------------------------------------------------------------ one source, one key
def source_keys(rows):
    """A key per row that names its source, so that rows of one article count as one source even
    when one of them carries its DOI and another only its PubMed ID or its reference text.
    `rows` are (doi, pmid, reference_full, citation). The link is made only from identifiers the
    rows themselves carry, and only where it is unambiguous: a PubMed ID that stands with exactly
    one DOI, or a reference text that is the same word for word and stands with exactly one
    identifier. Keys: the DOI in lower case, "pmid:<id>", or "ref:<hash of the reference text>"."""
    import hashlib
    by_pmid, by_text = {}, {}
    for doi, pmid, ref, _ in rows:
        if doi and pmid:
            by_pmid.setdefault(pmid, set()).add(doi.lower())
    def own(doi, pmid):
        if doi:
            return doi.lower()
        if pmid:
            dois = by_pmid.get(pmid, ())
            return next(iter(dois)) if len(dois) == 1 else "pmid:" + pmid
        return None
    for doi, pmid, ref, _ in rows:
        k, text = own(doi, pmid), plain(ref)
        if k and len(text) >= 60:
            by_text.setdefault(text, set()).add(k)
    out = []
    for doi, pmid, ref, cit in rows:
        k, text = own(doi, pmid), plain(ref)
        if k is None and text:
            linked = by_text.get(text, ())
            k = next(iter(linked)) if len(linked) == 1 else None
        if k is None:
            text = text or plain(cit)
            k = "ref:" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12] if text else None
        out.append(k)
    return out
