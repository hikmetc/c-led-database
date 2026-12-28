# Lithium (serum or plasma or blood)

## Analyte

- **Component:** Lithium
- **System (matrix):** serum or plasma or blood
- **Kind of property:** Substance concentration
- **Reporting unit:** mmol/L
- **Analyte id:** `li`
- **Other spellings in the literature:** 

## Analytical performance specification

- **Selected APS:** 15.0% (allowable bias (relative), user-selected)

A row exceeds the APS when the absolute value of its numeric percent change is greater than the APS; nothing else decides it. A row without a numeric percent change cannot be judged and is counted as such. The machine-readable record is `lithium_plasma_serum_analyte.csv`; the derived build also carries `pct_change` per row, so a site can re-judge every row against a user-supplied APS instead of this one.

## Contents

| | |
|---|---|
| Interference causes | 5 |
| Evidence tables | 5 |
| Evidence rows | 198 |
| Rows with a numeric percent change (plottable) | 148 |
| Rows exceeding the 15.0% APS | 76 |
| Rows within the 15.0% APS | 72 |
| Rows that cannot be judged against it | 50 |
| Rows with a DOI | 60 |
| Rows with a PubMed ID | 8 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `li.blood_sampling_time_after_dose` | Blood sampling time after dose | `blood_sampling_time` | 87 |
| `li.storage_of_separated_serum_or_plasma` | Storage of separated serum or plasma | `storage_of_separated_serum_or_plasma` | 67 |
| `li.lithium_heparin_blood_collection_tube` | Lithium heparin blood collection tube | `lithium_heparin_blood_collection_tube` | 26 |
| `li.hemolysis_hemoglobin` | Hemolysis / hemoglobin | `hemolysis` | 17 |
| `li.sodium_heparin_tube` | Sodium heparin tube | `sodium_heparin_tube` | 1 |

## Files

- `lithium_plasma_serum_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `lithium_plasma_serum_interferent_list.csv` - the 5 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

