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
| Interference causes | 2 |
| Evidence tables | 2 |
| Evidence rows | 25 |
| Rows with a numeric percent change (plottable) | 23 |
| Rows exceeding the 1.5% APS | 3 |
| Rows within the 1.5% APS | 20 |
| Rows that cannot be judged against it | 2 |
| Rows with a DOI | 23 |
| Rows with a PubMed ID | 2 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `so2.liquid_heparin_contamination` | liquid heparin contamination | `iv_fluid_contamination` | 15 |
| `so2.air_bubbles_in_sample` | Air bubbles in sample | `air_contamination` | 10 |

## Files

- `oxygen_saturation_blood_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `oxygen_saturation_blood_interferent_list.csv` - the 2 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

