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
| Interference causes | 8 |
| Evidence tables | 8 |
| Evidence rows | 523 |
| Rows with a numeric percent change (plottable) | 384 |
| Rows exceeding the 12.0% APS | 190 |
| Rows within the 12.0% APS | 194 |
| Rows that cannot be judged against it | 139 |
| Rows with a DOI | 492 |
| Rows with a PubMed ID | 0 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `lac.delayed_sample_processing_and_room_temperature_storage` | Delayed sample processing and room-temperature storage | `Delayed sample processing and room-temperature storage` | 399 |
| `lac.collection_tube_and_anticoagulant` | Collection tube and anticoagulant | `collection_tube` | 68 |
| `lac.hematocrit_hemoglobin_concentration` | Hematocrit / hemoglobin concentration | `Hematocrit / hemoglobin concentration` | 22 |
| `lac.underfilled_tube_low_sample_volume` | Underfilled tube / low sample volume | `low sample volume` | 15 |
| `lac.venous_stasis_tourniquet` | Venous stasis (tourniquet) | `Venous stasis` | 10 |
| `lac.liquid_sodium_heparin_dilution` | Liquid sodium heparin dilution | `heparin contamination` | 3 |
| `lac.perchloric_acid` | Perchloric acid | `Perchloric acid` | 3 |
| `lac.squeezed_difficult_cannula_blood_draw` | Squeezed / difficult cannula blood draw | `difficult blood draw` | 3 |

## Files

- `lactate_blood_plasma_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `lactate_blood_plasma_interferent_list.csv` - the 8 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

