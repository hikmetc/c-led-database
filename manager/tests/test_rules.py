#!/usr/bin/env python3
"""The rules that read a value out of an evidence cell (scripts/textrules.py) and the unit rules
of the build (scripts/parquet_export.py): what they read, and what they must refuse to read."""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts"))
import parquet_export as PX  # noqa: E402
import textrules as T  # noqa: E402

n = 0


def ok(cond, what):
    global n
    n += 1
    if not cond:
        sys.exit(f"FAILED: {what}")


# ---- an absolute change: one number and its unit, or nothing
for cell, want in [
    ("+0.12 INR", (0.12, "INR")), ("-0.05 pH units (venous - arterial)", (-0.05, "pH")),
    ("+2.40 % (COHb percentage points)", (2.4, "%")), ("+11.7 %COHb", (11.7, "%")),
    ("−4.96 ng/L", (-4.96, "ng/L")), ("+0.52 kPa", (0.52, "kPa")), ("16 ng mL-1", (16.0, "ng/mL")),
    ("+1.3 mEq/L", (1.3, "mmol/L")), ("+79 torr", (79.0, "mmHg")), ("-3 +/- 5 mm Hg", (-3.0, "mmHg")),
    ("-0.35 (0.50) INR units", (-0.35, "INR")), ("+0.12 (INR)", (0.12, "INR")), ("- 4 mmHg", (-4.0, "mmHg")),
    ("8,2 mmHg (x)", (8.2, "mmHg")), ("1.5 mm Hg decrease", (-1.5, "mmHg")),
    ("13.8% decrease (absolute COHb difference, percentage points: 51.5% to 37.7%)", (-13.8, "%")),
    ("0.59 s (bias, 95% CI 0.31/0.86)", (0.59, "s")), ("-0.036 pH units (maximum) after 30/60 min", (-0.036, "pH")),
    ("0.04 (-0.01 to 0.08) mmol/L (Bland-Altman bias)", (0.04, "mmol/L")), ("+2.02 COHb% of total Hb (percentage points)", (2.02, "%")),
    ("-0.06% [95% LOA -0.19; 0.08]", (-0.06, "%")), ("0.5 mmol/L lower limit", (0.5, "mmol/L")), ("0.3 mmol/l.", (0.3, "mmol/L")),
]:
    ok(T.absolute_change(cell) == want, f"{cell!r} is read as {want}, got {T.absolute_change(cell)}")
for cell in ["-11 mm Hg to -44 mm Hg", "-0.2 to 0.4 mmol/L", "0.05-1.57% (median 0.67%)", "-0.35 s per degree C at 37 C",
             "3.2 mmol/L per 1.0 mmol/L K3EDTA", "-0.01 (30m) / -0.02 (60m)", "1.5e-3 pH", "1,234 ng/L",
             "not reported in the information source", "", "COHb", "+0.9 mEq/4 h", "0.01 pH units/10 min", "0.5 mmol/L/h",
             "1.54 % (abstract); 1.5 % (Results)", "0.2 mmol/L at the lower limit; 0.4 mmol/L at the upper limit", "1 234 ng/L"]:
    ok(T.absolute_change(cell) == (None, None), f"{cell!r} holds no single change and is not read, got {T.absolute_change(cell)}")
for cell in ["0.5 s.d.", "2 % of baseline", "0.5 %/h", "-35.0 percentage points of PT activity", "0.08"]:
    ok(T.absolute_change(cell)[1] is None, f"{cell!r} has no unit that may be judged, got {T.absolute_change(cell)}")

ok(T.absolute_change("+0.2 mmol/L at lower RI limit; +0.4 mmol/L at upper RI limit") == (None, None), "two values in two clauses are not one change")
ok(T.absolute_change("0.08") == (0.08, None) and T.absolute_change("0.08", "pH") == (0.08, "pH") and T.absolute_change("0.03 (arterial - venous)", "pH") == (0.03, "pH"),
   "a bare number has a unit only for an analyte that has a single unit")
ok(T.absolute_change("0.05, 0.07", "pH") == (None, None), "a list of bare numbers is not one change")
ok(T.absolute_change("0.5 s.d.", "pH") == (0.5, None) and T.absolute_change("0.59 s", "pH") == (0.59, "s"), "...and never when other words or another unit follow")

# ---- the verdict that was written
for text, want in [
    ("Significant - +20% exceeds user APS 3%", "exceeds"), ("Not significant - does not exceed user APS 2%", "within"),
    ("Not significant (limit not exceeded)", "within"), ("Significant - cannot be within user APS 3%", "exceeds"),
    ("Significant at low cTnI - exceeds; not significant at higher (within)", "exceeds"),
    ("Not computable vs user APS 1.5% - exceeds the study criterion", "not_computable"),
    ("not reported in the information source", "not_reported"), ("No call", "other"), ("", "other"),
    ("Significant per the study's own limit; user APS 3% cannot be applied numerically", "not_computable"),
    ("Not significant up to 50 ul per study; user APS 3%", "other"),
    ("Significant - relative error not <10% per study criterion, therefore exceeds user APS 3%", "exceeds"),
    ("Not significant - 1.0% (calculated) within user APS 3% (change also non-significant per study)", "within"),
    ("Significant effect cannot be confirmed or excluded vs user APS 3% - all changes within the RiliBAK TEa", "other"),
    ("Not determinable - the change would exceed user APS 1% only if the baseline were lower", "not_computable"),
]:
    ok(T.aps_verdict(text) == want, f"{text!r} is a verdict of {want}, got {T.aps_verdict(text)}")

# ---- a DOI, whole
for text, want in [
    ("10.1016/S0379-0738(03)00011-2", "10.1016/S0379-0738(03)00011-2"), ("(doi:10.1000/abc).", "10.1000/abc"),
    ("10.1016/j.x.2020.01.001)(Epub)", "10.1016/j.x.2020.01.001"), ("10.1000/abc(accessed 2020)", "10.1000/abc"),
    ("https://doi.org/10.1373/clinchem.2004.040063>", "10.1373/clinchem.2004.040063"), ("no identifier", None),
]:
    ok(T.find_doi(text) == want, f"the DOI in {text!r} is {want}, got {T.find_doi(text)}")

# ---- the reporting unit of an analyte: the first unit of its Unit text, if the build reads it
for unit, want in [
    ("mmHg (kPa)", "mmHg"), ("mm Hg (kPa)", "mmHg"), ("ng/L (pg/mL)", "ng/L"), ("pg/mL", "ng/L"), ("ng/mL (nmol/L)", "ng/mL"),
    ("µg/L", "ng/mL"), ("mmol/L (mEq/L)", "mmol/L"), ("pH unit", "pH"), ("% of total haemoglobin", "%"), ("%", "%"),
    ("ratio (INR); s (PT)", "INR"), ("seconds", "s"),
    ("mg/L (ng/mL)", None), ("g/L (% of total)", None), ("%CV", None), ("nmol/L/s", None), ("U/L", None), ("mg/dL", None), ("", None),
]:
    ok(PX.reporting_unit({"unit": unit}) == want, f"the reporting unit of {unit!r} is {want}, got {PX.reporting_unit({'unit': unit})}")

# ---- conversions: exact ones only
po2, dig, tn, inr = {"unit": "mmHg (kPa)"}, {"unit": "ng/mL (nmol/L)", "molar_mass": 780.95}, {"unit": "ng/L (pg/mL)"}, {"unit": "ratio (INR); s (PT)"}
ok(PX.to_reporting_unit(1.0, "kPa", po2) == 7.50062 and PX.to_reporting_unit(5.0, "mmHg", po2) == 5.0, "kPa becomes mmHg; mmHg stays as it is")
ok(PX.to_reporting_unit(0.03, "ng/mL", tn) == 30.0, "ng/mL becomes ng/L")
ok(PX.to_reporting_unit(1.0, "nmol/L", dig) == 0.78095, "nmol/L becomes ng/mL through the molar mass of the analyte")
ok(PX.to_reporting_unit(1.0, "nmol/L", {"unit": "ng/mL"}) is None, "without a molar mass, nmol/L is not converted")
ok(PX.to_reporting_unit(0.3, "s", inr) is None and PX.to_reporting_unit(0.3, None, inr) is None and PX.to_reporting_unit(None, "INR", inr) is None,
   "seconds are not an INR; no unit or no value gives nothing")
ok(PX.exceeds_default(dict(po2, aps_percent=3.0), 4.0, 0.1, "kPa") is True and PX.exceeds_default(dict(po2, aps_percent=3.0), None, 9, "mmHg") is None,
   "a percentage default is judged on the percent change alone")
absd = dict(po2, aps_percent=3.0, aps_absolute=3.0, aps_absolute_unit="mmHg")
ok(PX.exceeds_default(absd, 99.0, 0.5, "kPa") is True and PX.exceeds_default(absd, 99.0, 0.3, "kPa") is False and PX.exceeds_default(absd, 99.0, None, None) is None,
   "an absolute default is judged on the change brought to the reporting unit (0.5 kPa is 3.75 mmHg)")
ok(PX.default_aps(dict(po2, aps_percent=3.0, aps_absolute=0, aps_absolute_unit="mmHg"))[0] == "percent"
   and PX.default_aps(dict(po2, aps_percent=3.0, aps_absolute=3.0, aps_absolute_unit="furlong"))[0] == "percent", "a value of 0 or an unknown unit is not an absolute default")
print(f"rule checks: all {n} passed")
