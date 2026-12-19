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
| Interference causes | 24 |
| Evidence tables | 24 |
| Evidence rows | 283 |
| Rows with a numeric percent change (plottable) | 170 |
| Rows exceeding the 1.5% APS | 101 |
| Rows within the 1.5% APS | 69 |
| Rows that cannot be judged against it | 113 |
| Rows with a DOI | 202 |
| Rows with a PubMed ID | 2 |

## Interference causes

| interferent_id | Interferent | Concept | Rows |
|---|---|---|---|
| `so2.storage_time` | Storage time | `storage_time` | 70 |
| `so2.hemoglobin_variants_low_affinity_or_abnormal_absorption` | Hemoglobin variants (low-affinity or abnormal absorption) | `Hemoglobin variants` | 26 |
| `so2.syringe_type_material` | syringe type / material | `syringe_material` | 20 |
| `so2.leukocytosis` | leukocytosis | `leukocytosis` | 19 |
| `so2.liquid_heparin_contamination` | liquid heparin contamination | `iv_fluid_contamination` | 15 |
| `so2.methemoglobin_forming_hemoglobin_variants` | Methemoglobin-forming hemoglobin variants | `methemoglobin` | 15 |
| `so2.sickle_cell_hemoglobin_hbs` | Sickle cell hemoglobin (hbs) | `Sickle cell hemoglobin (hbs)` | 15 |
| `so2.hydroxocobalamin` | Hydroxocobalamin | `hydroxocobalamin` | 12 |
| `so2.air_bubbles_in_sample` | Air bubbles in sample | `air_contamination` | 10 |
| `so2.gaseous_anesthetic_tracer_gases_cyclopropane_sf6_ethane` | Gaseous anesthetic/tracer gases (cyclopropane, sf6, ethane) | `anesthetic` | 10 |
| `so2.storage_temperature` | storage temperature | `storage_temperature` | 10 |
| `so2.bilirubin` | bilirubin | `bilirubin` | 9 |
| `so2.perfluorocarbon_emulsion_perflubron` | perfluorocarbon emulsion (perflubron) | `perfluorocarbon` | 8 |
| `so2.rasburicase` | rasburicase | `rasburicase` | 8 |
| `so2.pneumatic_tube_transport` | Pneumatic tube transport | `pneumatic_transport` | 7 |
| `so2.hemoglobin_based_oxygen_carriers` | hemoglobin-based oxygen carriers | `oxygen_carrier` | 6 |
| `so2.methemoglobin` | Methemoglobin | `methemoglobin` | 5 |
| `so2.hemolysis` | Hemolysis | `hemolysis` | 4 |
| `so2.lipemia` | Lipemia | `lipemia` | 4 |
| `so2.methylene_blue` | Methylene blue | `Methylene blue` | 3 |
| `so2.thrombocytosis` | thrombocytosis | `thrombocytosis` | 3 |
| `so2.fetal_hemoglobin` | Fetal hemoglobin | `Fetal hemoglobin` | 2 |
| `so2.carboxyhemoglobin` | carboxyhemoglobin | `carboxyhemoglobin` | 1 |
| `so2.local_anesthetics_benzocaine_prilocaine` | Local anesthetics (benzocaine, prilocaine) | `local_anesthetics` | 1 |

## Files

- `oxygen_saturation_blood_analyte.csv` - the analyte record: component, system, unit, selected APS.
- `oxygen_saturation_blood_interferent_list.csv` - the 24 interference causes, with ids and concepts.
- `database/` - the source evidence tables, one CSV per interferent, all sharing the same 29 columns (see `meta/data_dictionary.csv`).

