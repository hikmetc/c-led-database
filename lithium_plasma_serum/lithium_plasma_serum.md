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
| Interference causes | 4 |
| Evidence tables | 4 |
| Evidence rows | 175 |
| Rows with a numeric percent change (plottable) | 141 |
| Rows exceeding the 15.0% APS | 70 |
| Rows within the 15.0% APS | 71 |
| Rows that cannot be judged against it | 34 |
| Rows with a DOI | 58 |
| Rows with a PubMed ID | 8 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `li.blood_sampling_time_after_dose` | Blood sampling time after dose | `blood_sampling_time` | 87 |
| `li.storage_of_separated_serum_or_plasma` | Storage of separated serum or plasma | `storage_of_separated_serum_or_plasma` | 67 |
| `li.hemolysis_hemoglobin` | Hemolysis / hemoglobin | `hemolysis` | 17 |
| `li.menstrual_cycle_phase_oral_contraceptives` | Menstrual cycle phase / oral contraceptives | `oral_contraceptives` | 4 |

## Files

- `lithium_plasma_serum_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `lithium_plasma_serum_interferent_list.csv` - the 4 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

