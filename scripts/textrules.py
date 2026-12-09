# -*- coding: utf-8 -*-
"""Rules that read a value out of the prose of an evidence cell: a DOI, the verdict written
against the APS, an absolute change with its unit. The build (build_dataset.py) and the
inclusion screening (screening.py) use the same rules, so they cannot drift apart.

Nothing here changes a source cell or guesses a value: a cell that cannot be read with
certainty yields None."""
import re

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
        return "within" if lead.group(1) else "exceeds"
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
    (r"ph(?:\s*units?)?", "pH"),
    # a percentage that is itself the quantity (COHb, saturation), never "% of baseline" or "%/h"
    (r"(?:co-?hb\s*)?%\s*(?:-?\s*points?|co-?hb|hbco|of\s+t?hb)?(?:\s*points?)?(?=\s*(?:$|[(;,.]|decrease|increase|lower|higher|fall|rise|co\b|saturation))|(?:co-?hb\s*)?%\s*(?:co-?hb|hbco)\b|percentage\s*points?(?!\s+of\b)", "%"),
    (r"(?:mm\s*hg|torr)", "mmHg"),
    (r"kpa", "kPa"),
    (r"(?:mmol|meq)\s*/\s*l(?:iter|itre)?", "mmol/L"),
    (r"nmol\s*/\s*l(?:iter|itre)?|pmol(?:e)?\s*/\s*ml", "nmol/L"),
    (r"(?:ng\s*/\s*ml|ng\s*ml\s*-1|(?:ug|µg|μg|mcg|microgram)\s*/\s*l(?:iter|itre)?)", "ng/mL"),
    (r"(?:ng\s*/\s*l(?:iter|itre)?|pg\s*/\s*ml)", "ng/L"),
    (r"inr(?:\s*units?)?", "INR"),
    (r"(?:seconds|second|secs|sec|s)", "s"),
]
_ABS = re.compile(r"\s*([-+]?)\s*(\d+(?:[.,]\d+)?)(.*)", re.S)
_DOWN = re.compile(r"\b(decrease[ds]?|lower|fall|fell|drop(?:ped)?|reduction|reduced)\b", re.I)
_UP = re.compile(r"\b(increase[ds]?|higher|rise|rose|gain)\b", re.I)


def absolute_change(v):
    """(number, unit) from a cell such as "+0.12 INR", "-0.05 pH units (venous - arterial)" or
    "+2.40 % (COHb percentage points)".

    (None, None) when the cell does not hold one change: no leading number, a range
    ("-0.2 to 0.4", "0.5-1.2"), several values ("-0.01 (30m) / -0.02 (60m)"), a rate ("-0.35 s
    per degree C"), a thousands separator or an exponent. (number, None) when the unit is not
    one of the recognised ones. An unsigned number followed by "decrease" is negative."""
    v = (v or "").strip().replace("−", "-").replace("–", "-").replace("—", "-")
    if not v or re.match(r"(?i)not (reported|comput|calcul|applic|stated)", v):
        return None, None
    m = _ABS.match(v)
    if not m:
        return None, None
    sign, digits, rest = m.groups()
    if "," in digits and len(digits.split(",")[1]) == 3:        # 1,234: thousands or decimal, cannot be told
        return None, None
    if re.match(r"\s*(?:[eE][-+]?\d|[.,]\d|\s*(?:to|-|/)\s*[-+]?\d)", rest):   # exponent, 1,234.5, a range, several values
        return None, None
    try:
        n = float(sign + digits.replace(",", "."))
    except ValueError:
        return None, None
    if not -1e9 < n < 1e9:
        return None, None
    text = rest.strip().lower()
    text = re.sub(r"^(?:\+/-|±)\s*\d+(?:\.\d+)?\s*", "", text)       # "-3 +/- 5 mm Hg": the unit follows the spread
    text = re.sub(r"^\(\s*\d+(?:\.\d+)?\s*\)\s*", "", text)               # "-0.35 (0.50) INR units": a spread in brackets
    text = text.lstrip("( ")                                              # "+0.12 (INR)", "-0.02 (pH units; ...)"
    unit = None
    for pattern, name in ABS_UNITS:
        u = re.match(r"(?:" + pattern + r")(?![a-z/.])", text)
        if u:
            unit, text = name, text[u.end():]
            break
    head = text[:40] if len(text) <= 40 else re.sub(r"\w+$", "", text[:40])     # never judge on a word cut in two ("per|centage")
    if re.search(r"\bper\b|/\s*[-+]?\d", head):                                     # a rate, or one of several values
        return None, None
    if re.match(r"\s*(?:per\b|/)", head) or re.match(r"\s*(?:to|-)\s*[-+]?\d", head):   # a rate, or a range after the unit
        return None, None
    if not sign:
        if _DOWN.match(head.strip()) and not _UP.search(head):
            n = -n
    return n, unit
