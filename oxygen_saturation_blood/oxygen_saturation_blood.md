# oxygen saturation (blood) (Blood)

## Analyte

- **Component:** oxygen saturation (blood)
- **System (matrix):** Blood
- **Kind of property:** %
- **Reporting unit:** %
- **Analyte id:** `so2`
- **Other spellings in the literature:** 

## Analytical performance specification

- **Selected APS:** 1.5% (allowable bias (relative), user-selected)

A row exceeds the APS when the absolute value of its numeric percent change is greater than the APS; nothing else decides it. A row without a numeric percent change cannot be judged and is counted as such. The machine-readable record is `oxygen_saturation_blood_analyte.csv`; the derived build also carries `pct_change` per row, so a site can re-judge every row against a user-supplied APS instead of this one.

## Contents

| | |
|---|---|
| Interference causes | 1 |
| Evidence tables | 1 |
| Evidence rows | 10 |
| Rows with a numeric percent change (plottable) | 9 |
| Rows exceeding the 1.5% APS (absolute percent change above it) | 1 |
| Rows within the 1.5% APS | 8 |
| Rows that cannot be judged (no numeric percent change) | 1 |
| Rows with a DOI | 9 |
| Rows with a PubMed ID | 0 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `so2.air_bubbles_in_sample` | Air bubbles in sample | `air_contamination` | 10 |

## Files

- `oxygen_saturation_blood_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `oxygen_saturation_blood_interferent_list.csv` - the 1 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

