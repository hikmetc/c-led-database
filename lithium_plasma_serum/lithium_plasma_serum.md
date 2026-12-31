# Lithium (serum, plasma or blood)

## Analyte

- **Component:** Lithium
- **System (matrix):** serum, plasma or blood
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
| Interference causes | 23 |
| Evidence tables | 23 |
| Evidence rows | 560 |
| Rows with a numeric percent change (plottable) | 308 |
| Rows exceeding the 15.0% APS | 122 |
| Rows within the 15.0% APS | 186 |
| Rows that cannot be judged against it | 252 |
| Rows with a DOI | 212 |
| Rows with a PubMed ID | 8 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `li.blood_sampling_time_after_dose` | Blood sampling time after dose | `blood_sampling_time` | 87 |
| `li.storage_of_separated_serum_or_plasma` | Storage of separated serum or plasma | `storage_of_separated_serum_or_plasma` | 67 |
| `li.collection_tube_type_unspecified` | Collection tube type (unspecified) | `collection_tube_type_unspecified` | 61 |
| `li.clot_activator_silicone_surfactant_in_collection_tubes` | Clot activator / silicone surfactant in collection tubes | `clot_activator_silicone_surfactant_in_collection_tubes` | 55 |
| `li.dried_blood_spot_matrix` | Dried blood spot matrix | `dried_blood_spot_matrix` | 51 |
| `li.hematocrit_red_cells` | Hematocrit / red cells | `red_cells` | 45 |
| `li.delayed_separation_storage_of_clotted_blood` | Delayed separation / storage of clotted blood | `delayed_separation_storage_of_clotted_blood` | 44 |
| `li.whole_blood_instead_of_serum_or_plasma` | Whole blood instead of serum or plasma | `whole_blood_instead_of_serum_or_plasma` | 18 |
| `li.hemolysis_hemoglobin` | Hemolysis / hemoglobin | `hemolysis` | 17 |
| `li.potassium` | Potassium | `potassium` | 16 |
| `li.sodium` | Sodium | `sodium` | 15 |
| `li.lithium_heparin_blood_collection_tube` | Lithium heparin blood collection tube | `lithium_heparin_blood_collection_tube` | 13 |
| `li.icterus_bilirubin` | Icterus / bilirubin | `bilirubin` | 11 |
| `li.calcium` | Calcium | `calcium` | 10 |
| `li.chloride_sodium_chloride_matrix` | Chloride / sodium chloride matrix | `sodium_chloride_matrix` | 10 |
| `li.magnesium` | Magnesium | `magnesium` | 10 |
| `li.lipemia_triglycerides` | Lipemia / triglycerides | `lipemia` | 9 |
| `li.underfilling_of_lithium_heparin_tubes` | Underfilling of lithium heparin tubes | `underfilling_of_lithium_heparin_tubes` | 9 |
| `li.nsaids` | NSAIDs | `nsaids` | 4 |
| `li.sample_ph_increase_co2_loss` | Sample pH increase (CO2 loss) | `sample_ph_increase_co2_loss` | 4 |
| `li.aspirin` | Aspirin | `aspirin` | 2 |
| `li.sodium_heparin_tube` | Sodium heparin tube | `sodium_heparin_tube` | 1 |
| `li.theophylline` | Theophylline | `theophylline` | 1 |

## Files

- `lithium_plasma_serum_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `lithium_plasma_serum_interferent_list.csv` - the 23 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

