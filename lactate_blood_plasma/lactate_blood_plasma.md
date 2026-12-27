# Lactate (plasma, blood)

## Analyte

- **Component:** Lactate
- **System (matrix):** plasma, blood
- **Kind of property:** substance concentration
- **Reporting unit:** mmol/L
- **Analyte id:** `lac`
- **Other spellings in the literature:** 

## Analytical performance specification

- **Selected APS:** 12.0% (allowable bias (relative), user-selected)
- **Note:** https://biologicalvariation.eu/api/search/by_analyte?format=html&query=lac

A row exceeds the APS when the absolute value of its numeric percent change is greater than the APS; nothing else decides it. A row without a numeric percent change cannot be judged and is counted as such. The machine-readable record is `lactate_blood_plasma_analyte.csv`; the derived build also carries `pct_change` per row, so a site can re-judge every row against a user-supplied APS instead of this one.

## Contents

| | |
|---|---|
| Interference causes | 36 |
| Evidence tables | 36 |
| Evidence rows | 1,198 |
| Rows with a numeric percent change (plottable) | 700 |
| Rows exceeding the 12.0% APS | 378 |
| Rows within the 12.0% APS | 322 |
| Rows that cannot be judged against it | 498 |
| Rows with a DOI | 953 |
| Rows with a PubMed ID | 33 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `lac.delayed_sample_processing_and_room_temperature_storage` | Delayed sample processing and room-temperature storage | `delayed_analysis` | 399 |
| `lac.method_and_platform_dependent_bias` | Method- and platform-dependent bias | `method_and_platform_dependent_bias` | 338 |
| `lac.glycolate_glycolic_acid` | Glycolate (glycolic acid) | `glycolic_acid` | 92 |
| `lac.collection_tube_and_anticoagulant` | Collection tube and anticoagulant | `collection_tube` | 68 |
| `lac.bilirubin_icterus` | Bilirubin (icterus) | `bilirubin` | 27 |
| `lac.hemolysis_free_hemoglobin` | Hemolysis (free hemoglobin) | `hemolysis` | 25 |
| `lac.ascorbic_acid_sodium_ascorbate` | Ascorbic acid (sodium ascorbate) | `ascorbic_acid` | 24 |
| `lac.glyoxylic_acid_glyoxylate` | Glyoxylic acid (glyoxylate) | `glyoxylic_acid` | 24 |
| `lac.hematocrit_hemoglobin_concentration` | Hematocrit / hemoglobin concentration | `hematocrit` | 22 |
| `lac.high_humidity_poc_test_strips` | High humidity (POC test strips) | `high_humidity` | 19 |
| `lac.hydroxocobalamin` | Hydroxocobalamin | `hydroxocobalamin` | 17 |
| `lac.underfilled_tube_low_sample_volume` | Underfilled tube / low sample volume | `collection_tube` | 15 |
| `lac.ethanol` | Ethanol | `ethanol` | 13 |
| `lac.oxalate` | Oxalate | `oxalate` | 13 |
| `lac.ethylene_glycol_parent_compound` | Ethylene glycol (parent compound) | `ethylene_glycol` | 10 |
| `lac.intravenous_fluid_contamination_lactated_ringer_s_and_crystalloids` | Intravenous fluid contamination (lactated Ringer's and crystalloids) | `intravenous_fluid_contamination` | 10 |
| `lac.venous_stasis_tourniquet` | Venous stasis (tourniquet) | `tourniquet_stasis` | 10 |
| `lac.fluoride_oxalate_tube` | Sodium fluoride / potassium oxalate tube | `collection_tube` | 9 |
| `lac.formate` | Formate | `formate` | 8 |
| `lac.leukocytosis` | Leukocytosis | `leukocytosis` | 8 |
| `lac.acetaminophen` | Acetaminophen | `drug_interference` | 6 |
| `lac.molecular_oxygen` | Molecular oxygen | `molecular_oxygen` | 6 |
| `lac.beta_hydroxybutyrate` | Beta-hydroxybutyrate | `beta_hydroxybutyrate` | 4 |
| `lac.hemoglobin_based_oxygen_carriers_hbocs` | Hemoglobin-based oxygen carriers (HBOCs) | `hemoglobin_based_oxygen_carriers` | 3 |
| `lac.lipemia` | Lipemia | `lipemia` | 3 |
| `lac.liquid_sodium_heparin_dilution` | Liquid sodium heparin dilution | `anticoagulant_contamination` | 3 |
| `lac.mannitol` | Mannitol | `mannitol` | 3 |
| `lac.perchloric_acid` | Perchloric acid | `perchloric_acid` | 3 |
| `lac.sample_ph` | Sample pH | `sample_ph` | 3 |
| `lac.squeezed_difficult_cannula_blood_draw` | Squeezed / difficult cannula blood draw | `collection_technique` | 3 |
| `lac.uric_acid` | Uric acid | `uric_acid` | 3 |
| `lac.lidocaine` | Lidocaine | `local_anesthetics` | 2 |
| `lac.pyruvate` | Pyruvate | `pyruvate` | 2 |
| `lac.eltrombopag` | Eltrombopag | `drug_interference` | 1 |
| `lac.exogenous_lipid_emulsion` | Exogenous lipid emulsion | `lipemia` | 1 |
| `lac.glucose` | Glucose | `glucose` | 1 |

## Files

- `lactate_blood_plasma_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `lactate_blood_plasma_interferent_list.csv` - the 36 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

