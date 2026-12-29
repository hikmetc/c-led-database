#!/usr/bin/env python3
"""Direct tests of the rejection rules in scripts/screening.py. No files are changed.
Run:  .venv/bin/python manager/tests/test_screening.py"""
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts"))
import screening as S

failed = 0


def check(what, got, want):
    global failed
    if got != want:
        failed += 1
        print(f"  FAILED  {what}: got {got!r}, expected {want!r}")
    else:
        print(f"  ok      {what}")


# ---- criterion 22: the system is a definition; every matrix it names is accepted
def kind(system, sample):
    return S.specimen_mismatch(system, sample)[0]


check("'Plasma or blood' accepts citrated whole blood", kind("Plasma or blood", "Citrated whole blood from outpatients on oral anticoagulation therapy; centrifuged just before each test"), None)
check("'Plasma or blood' accepts plasma", kind("Plasma or blood", "Pooled normal plasma"), None)
check("'Plasma or blood' rejects serum", kind("Plasma or blood", "Serum"), "matrix")
check("'Serum or plasma' accepts plasma", kind("Serum or plasma", "Heparinized plasma"), None)
check("'Serum or plasma' accepts serum", kind("Serum or plasma", "Human serum pool"), None)
check("'Serum or plasma' rejects whole blood", kind("Serum or plasma", "Whole blood"), "matrix")
check("'Serum, plasma or whole blood' accepts whole blood", kind("Serum, plasma or whole blood", "EDTA whole blood"), None)
check("'Serum' rejects plasma", kind("Serum", "Heparinized plasma, spiked"), "matrix")
check("'Serum' accepts serum described with its blood draw", kind("Serum", "Serum (blood drawn 1 h after dosing)"), None)
check("'Platelet-poor plasma (citrated)' rejects citrated whole blood", kind("Platelet-poor plasma (citrated)", "Citrated whole blood"), "matrix")
check("'Platelet-poor plasma (citrated)' accepts plasma", kind("Platelet-poor plasma (citrated)", "Citrated plasma, pooled"), None)
check("'Blood' accepts whole blood of any vessel", kind("Blood", "Venous whole blood, heparinized syringe"), None)
check("'Blood' rejects serum", kind("Blood", "Serum"), "matrix")
check("'Blood (arterial)' rejects venous blood", kind("Blood (arterial)", "Venous whole blood, heparinized syringe"), "vessel")
check("'Blood (arterial)' rejects capillary blood", kind("Blood (arterial)", "Capillary blood"), "vessel")
check("'Blood (arterial)' accepts arterial blood", kind("Blood (arterial)", "Arterial blood, heparinized"), None)
check("'Blood (arterial)' accepts blood of an unstated vessel", kind("Blood (arterial)", "Whole blood"), None)
check("'Blood (arterial)' points out a mixed description", kind("Blood (arterial)", "Arterial and venous blood"), "mixed")
check("'Blood (arterial or venous)' accepts venous blood", kind("Blood (arterial or venous)", "Venous whole blood"), None)
check("an unstated sample type is never a mismatch", kind("Serum", "not reported in the information source"), None)
check("a sample type naming both whole blood and plasma keeps both", S.specimen_profile("Whole blood and plasma from the same donors")[1], {"blood", "plasma"})
check("a description that leads with blood stays blood when it quotes 'serum'", kind("Blood", "Blood from a 3-month-old girl (abstract: 'serum COHb')"), None)
check("red cells resuspended in plasma are not a plasma specimen", kind("Blood", "Human erythrocytes resuspended in plasma (heparinized arterial blood)"), None)
check("serum that came from blood is still serum", kind("Blood", "Serum (blood drawn after 1 h)"), "matrix")
check("the form explains 'Plasma or blood'", "accepts plasma, whole blood" in S.accepted_specimens("Plasma or blood"), True)
check("the form explains a text without a rule", S.accepted_specimens("Urine").startswith("No specimen rule"), True)

# ---- criterion 21: the specimen is animal
for text in ["Rat serum (Wistar male rats)", "Equine arterial blood (facial artery), 10 horses", "Whole blood (Dogs); anaerobic",
             "Arterial blood, anesthetized dogs (in vivo)", "Citrated plasma from 20 clinically normal dogs", "Stillborn piglet chest cavity fluid",
             "Bovine whole blood fortified in vitro with CO gas", "In vivo (dog tongue probe)"]:
    check(f"animal specimen: {text[:44]}", bool(S.animal_specimen(text)), True)
for text in ["Human serum", "Pooled normal plasma, spiked with sodium heparin (porcine intestinal mucosa)",
             "Digoxin-free human serum spiked with digoxin and digoxin immune Fab (ovine)", "Serum containing bovine serum albumin",
             "Phosphate saline buffer pH 7.4 containing bovine gamma-globulin", "Citrated plasma; rabbit brain thromboplastin",
             "Plasma from patients treated with ovine Fab fragments", "Cells in fetal bovine serum", "Whole blood, heparinized",
             "Serum, VACUETTE 5 ml CAT Serum Separator Clot Activator tubes"]:
    check(f"not an animal specimen: {text[:40]}", bool(S.animal_specimen(text)), False)

# ---- a whole row: reasons, and the exception for causes that are about the specimen
HDR = ["Analyte", "Interferent", "Platform/Brand/Method", "Analyzer/Instrument", "Assay generation/version", "Direction of effect",
       "Direction (study criterion)", "Direction (user APS)", "Interferent concentration (exact, with units)", "Baseline analyte concentration",
       "Final analyte concentration", "Absolute change (as reported)", "Percentage change (as reported)", "Absolute change (calculated)",
       "Percentage change (calculated)", "Magnitude of change (verbatim from source)", "Significant-bias threshold",
       "Clinical significance vs user APS", "Sample type", "Study method details", "Physiologically realistic concentration?",
       "Study design appropriate?", "Clinically significant effect?", "Real-world conditions reflected?", "Additional sources of bias",
       "Notes", "Citation", "Full reference (from PDF)", "doi"]
NR = "not reported in the information source"
base = dict.fromkeys(HDR, NR)
base.update({"Analyte": "Oxygen partial pressure", "Interferent": "Hemolysis", "Platform/Brand/Method": "Blood gas analyser",
             "Direction of effect": "↑", "Percentage change (calculated)": "5.0", "Clinical significance vs user APS": "exceeds user APS 3%",
             "Sample type": "Venous whole blood", "Citation": "Smith 2020, Table 1", "doi": "10.1000/xyz123"})
analyte = {"folder": "nowhere_blood", "component": "Oxygen partial pressure", "prefix": "po2", "synonyms": "pO2", "aps_percent": 3.0,
           "system": "Blood (arterial)"}
res = S.screen([dict(base)], analyte, "/nonexistent")[0]
check("venous blood for an arterial analyte is rejected by criterion 22", [e["no"] for e in res["reject"]], [22])
res = S.screen([dict(base)], analyte, "/nonexistent", concept="sample_type")[0]
check("...but only pointed out when the cause is about the specimen", ([e["no"] for e in res["reject"]], [e["no"] for e in res["check"]]), ([], [22]))
res = S.screen([dict(base, **{"Sample type": "Arterial blood"})], analyte, "/nonexistent")[0]
check("arterial blood passes", res["reject"], [])
res = S.screen([dict(base, **{"Sample type": "Equine arterial blood"})], analyte, "/nonexistent")[0]
check("an animal specimen is rejected by criterion 21", [e["no"] for e in res["reject"]], [21])
res = S.screen([dict(base, **{"Sample type": "Arterial blood", "Percentage change (calculated)": "1.0"})], analyte, "/nonexistent")[0]
check("a verdict contradicting the number is rejected by criterion 17", [e["no"] for e in res["reject"]], [17])
res = S.screen([dict(base, **{"Sample type": "Arterial blood", "Percentage change (calculated)": "3.0"})], analyte, "/nonexistent")[0]
check("a change exactly equal to the APS is not a contradiction", res["reject"], [])
res = S.screen([dict(base, **{"Sample type": "Arterial blood"})] * 2, analyte, "/nonexistent")
check("the second of two identical rows is a duplicate (criterion 8)", ([e["no"] for e in res[0]["reject"]], [e["no"] for e in res[1]["reject"]]), ([], [8]))
res = S.screen([dict(base, **{"Sample type": "Arterial blood", "Citation": "file_12.pdf", "doi": NR})], analyte, "/nonexistent")[0]
check("no DOI, no reference and a citation without author and year: criterion 1", [e["no"] for e in res["reject"]], [1])
res = S.screen([dict(base, **{"Sample type": "Arterial blood", "doi": "doi unknown"})], analyte, "/nonexistent")[0]
check("a malformed DOI: criterion 9", [e["no"] for e in res["reject"]], [9])


# ---- criteria that point a row out for a person (11 to 15, 18, 19), and retraction (16)
ok_row = dict(base, **{"Sample type": "Arterial blood"})


def nos(res, key="check"):
    return sorted(e["no"] for e in res[key])


res = S.screen([dict(ok_row)], analyte, "/nonexistent")[0]
check("a plain, consistent row is neither rejected nor pointed out", (res["reject"], res["check"]), ([], []))
res = S.screen([dict(ok_row, Interferent="Glass syringe - GLASS COMPARATOR; room temperature")], analyte, "/nonexistent")[0]
check("a comparator arm with a direction is pointed out (criterion 11), not rejected", (res["reject"], nos(res)), ([], [11]))
res = S.screen([dict(ok_row, Interferent="Closed-tube comparator", **{"Direction of effect": "\u2194"})], analyte, "/nonexistent")[0]
check("a comparator arm without an up or down direction is left alone", nos(res), [])
res = S.screen([dict(ok_row, **{"Percentage change (calculated)": "-5.0"})], analyte, "/nonexistent")[0]
check("an upward direction with a negative change is pointed out (criterion 14)", nos(res), [14])
res = S.screen([dict(ok_row, **{"Percentage change (calculated)": "12.5", "Percentage change (as reported)": "4.0"})], analyte, "/nonexistent")[0]
check("calculated and reported change that disagree are pointed out (criterion 15)", nos(res), [15])
res = S.screen([dict(ok_row, **{"Percentage change (calculated)": "5.0", "Percentage change (as reported)": "5.2"})], analyte, "/nonexistent")[0]
check("...but not when they differ by rounding", nos(res), [])
res = S.screen([dict(ok_row, Notes="Review-reported secondary citation (Al-Awadhi et al. 2007)")], analyte, "/nonexistent")[0]
check("a value taken over from another publication is pointed out (criterion 18)", nos(res), [18])
res = S.screen([dict(ok_row, **{"Study method details": "Model-predicted value, not a directly measured cell"})], analyte, "/nonexistent")[0]
check("a modelled value is pointed out (criterion 19)", nos(res), [19])
res = S.screen([dict(ok_row, **{"Study method details": "Froth simulated by drawing 0.1 mL air into the syringe and shaking"})], analyte, "/nonexistent")[0]
check("an interference simulated in the laboratory is a measurement", nos(res), [])
res = S.screen([dict(ok_row, Citation="PMID12345678_Eriksson_et_al_2005_Clin_Chem.pdf", **{"Full reference (from PDF)": "Soosaipillai A, Brinc D. Cardio-Oncology 2025;11:5."})], analyte, "/nonexistent")[0]
check("a citation naming an author who is not in the full reference is pointed out (criterion 13)", nos(res), [13])
res = S.screen([dict(ok_row, Citation="PMID12345678_ArbiolRoca_2019.pdf", **{"Full reference (from PDF)": "Arbiol-Roca A, Imperiali CE. Stability of pH. Clin Chem Lab Med 2019."})], analyte, "/nonexistent")[0]
check("...but a hyphenated surname is the same author", nos(res), [])
two = [dict(ok_row, Citation="PMID11111111 Smith 2020", doi="10.1000/aaa"), dict(ok_row, Citation="PMID11111111 Smith 2020", doi="10.1000/bbb", Interferent="Lipaemia")]
res = S.screen(two, analyte, "/nonexistent")
check("one PMID attached to two DOIs is pointed out on both rows (criterion 13)", (nos(res[0]), nos(res[1])), ([13], [13]))

res = S.screen([dict(ok_row)], analyte, "/nonexistent", retracted={"10.1000/xyz123": True})[0]
check("an article that Crossref records as retracted is rejected (criterion 16)", nos(res, "reject"), [16])
res = S.screen([dict(ok_row)], analyte, "/nonexistent", retracted={"10.1000/xyz123": None})[0]
check("an article whose retraction status could not be asked is not rejected", res["reject"], [])

# criterion 17 is about the APS: a sentence that states the study's own call cannot contradict the number
res = S.screen([dict(ok_row, **{"Percentage change (calculated)": "9.0", "Clinical significance vs user APS": "Not significant per study (no significant difference); user APS 3%"})], analyte, "/nonexistent")[0]
check("'Not significant per study' with a change above the APS is not a contradiction", res["reject"], [])
res = S.screen([dict(ok_row, **{"Percentage change (calculated)": "9.0", "Clinical significance vs user APS": "Not significant - 9.0% (calculated) within user APS 3%"})], analyte, "/nonexistent")[0]
check("'Not significant ... within user APS' with a change above the APS still is", nos(res, "reject"), [17])
res = S.screen([dict(ok_row, **{"Percentage change (calculated)": "1.0", "Clinical significance vs user APS": "Not significant - 1.0% (calculated) does not exceed user APS 3%"})], analyte, "/nonexistent")[0]
check("'does not exceed' with a change inside the APS is consistent", res["reject"], [])

# criterion 12 needs the analyte's other tables: a throwaway database with one of them
import csv as _csv, tempfile
with tempfile.TemporaryDirectory() as root:
    os.makedirs(os.path.join(root, "nowhere_blood", "database"))
    measured = dict(ok_row, **{"Baseline analyte concentration": "67.4 % COHb (blood)", "Final analyte concentration": "59.3 % (pleural fluid)", "Percentage change (calculated)": "-12.0%",
                               "Direction of effect": "\u2193"})
    with open(os.path.join(root, "nowhere_blood", "database", "other_cause.csv"), "w", encoding="utf-8", newline="") as fh:
        w = _csv.DictWriter(fh, fieldnames=HDR)
        w.writeheader()
        w.writerow(dict(measured, Interferent="Pleural fluid used in place of blood"))
    same = dict(measured, Interferent="Low Hb concentration of body cavity fluid", **{"Baseline analyte concentration": "67.4% -> blood", "Final analyte concentration": "59.3 %"})
    res = S.screen([same], analyte, root, exclude_file="new_cause.csv")[0]
    check("the same source and numbers under another cause are pointed out (criterion 12), though the wording differs", (res["reject"], nos(res)), ([], [12]))
    res = S.screen([dict(same, doi="10.1000/another")], analyte, root, exclude_file="new_cause.csv")[0]
    check("...the same numbers from another source are a different measurement", nos(res), [])
    res = S.screen([dict(same, **{"Final analyte concentration": "58.0 %"})], analyte, root, exclude_file="new_cause.csv")[0]
    check("...and so is another final value", nos(res), [])

# criterion 10: a true change of the level is no error of the measurement
lith = {"folder": "lithium_blood", "component": "Lithium", "prefix": "li", "synonyms": "Li", "aps_percent": 15.0, "system": "Serum or plasma"}
ten = lambda r, a=analyte: (10 in nos(S.screen([dict(ok_row, **r)], a, "/nonexistent")[0], "reject"), 10 in nos(S.screen([dict(ok_row, **r)], a, "/nonexistent")[0]))
for what, r, want in (
        ("a row that calls itself an in vivo drug effect is rejected", {"Notes": "in vivo drug effect (not in vitro analytical interference)"}, (True, False)),
        ("...or says that the true level rises", {"Notes": "The diuretic raises the true serum lithium concentration; it is not an interference with the lithium assay."}, (True, False)),
        ("an infused fluid stays in scope, also when the line was cleared", {"Interferent": "Intravenous fluid infusion (lactated Ringer's, in vivo)", "Notes": "In vivo infusion effect, not specimen contamination"}, (False, False)),
        ("what the authors only argue is pointed out", {"Notes": "in vivo; authors argue this is a true elevation rather than assay interference"}, (False, True)),
        ("...but an infused drug that changes the level does not", {"Interferent": "Insulin infusion", "Notes": "in vivo drug effect, not an assay interference"}, (True, False)),
        ("...or that a poisoning is a true metabolic acidosis", {"Notes": "a true metabolic acidosis, not a measurement artifact"}, (True, False)),
        ("a spiking experiment is not, whatever its authors call the mechanism", {"Study method details": "Pools spiked with bilirubin", "Notes": "a biological interference rather than an analytical interference"}, (False, False)),
        ("a drug given to the patient that disturbs the assay is in scope", {"Study method details": "In vivo: serum of patients given canrenone, digoxin immunoassay", "Notes": "canrenone cross-reacts"}, (False, False)),
        ("a confounded clinical row is pointed out only", {"Notes": "Clinical series, not an analytical interference experiment"}, (False, True))):
    check(what + " (criterion 10)", ten(r), want)
check("patients on the analyte as a drug, with no word about assay or specimen, are pointed out",
      ten({"Interferent": "ACE inhibitors (lisinopril)", "Study method details": "Inpatient case report; lithium carbonate 900 mg/day, lisinopril added"}, lith), (False, True))
check("...but not when the study is about the tube", ten({"Interferent": "Clot activator", "Study method details": "Patients on lithium carbonate 900 mg/day; blood drawn into two tubes"}, lith), (False, False))
check("a person can give criterion 10 as the reason for any row", "out_of_scope" in S.MANUAL, True)

check("every criterion has its own number", len({c["no"] for c in S.CRITERIA.values()}), len(S.CRITERIA))
check("the criteria a person decides are never applied automatically",
      [k for k in ("comparator_arm", "same_result_elsewhere", "source_conflict", "direction_conflict", "change_conflict", "secondary_source", "modelled_value") if S.CRITERIA[k]["auto"]], [])

# ---- identifiers: one PubMed ID or none, and corrections that cannot reach another article
import textrules as _TR
check("one PubMed ID is read", _TR.find_pmid("Smith 2020, PMID 12345678"), "12345678")
check("the same PubMed ID twice is one", _TR.find_pmid("PMID12345678_Smith.pdf", "PMID: 12345678"), "12345678")
check("two PubMed IDs in one citation are none", _TR.find_pmid("insert, PMID15650033_Ellis.pdf & PMID36628561_Broz.pdf"), None)
_corr = {"10.5937/jom": {"only_where": "b0-56377", "doi": "10.5937/jomb0-56377"}, "10.1/x": {"only_where": "", "doi": "10.1/y"}}
check("a correction keyed on a DOI stem applies where its text stands", bool(_TR.correction_for(_corr, "10.5937/JOM", "DOI 10.5937/jom b0-56377")), True)
check("...and not to another article with the same stem", _TR.correction_for(_corr, "10.5937/jom", "DOI 10.5937/jom b0-11111"), None)
check("a correction without a condition applies to its DOI", bool(_TR.correction_for(_corr, "10.1/x", "")), True)
check("no correction for an unknown or missing DOI", (_TR.correction_for(_corr, "10.9/z"), _TR.correction_for(_corr, None)), (None, None))

print("\nscreening tests:", "all passed" if not failed else f"{failed} FAILED")
sys.exit(1 if failed else 0)
