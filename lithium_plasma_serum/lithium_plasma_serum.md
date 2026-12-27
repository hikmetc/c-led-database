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
| Interference causes | 1 |
| Evidence tables | 1 |
| Evidence rows | 87 |
| Rows with a numeric percent change (plottable) | 81 |
| Rows exceeding the 15.0% APS | 69 |
| Rows within the 15.0% APS | 12 |
| Rows that cannot be judged against it | 6 |
| Rows with a DOI | 13 |
| Rows with a PubMed ID | 0 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `li.blood_sampling_time_after_dose` | Blood sampling time after dose | `blood_sampling_time` | 87 |

## Files

- `lithium_plasma_serum_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `lithium_plasma_serum_interferent_list.csv` - the 1 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

