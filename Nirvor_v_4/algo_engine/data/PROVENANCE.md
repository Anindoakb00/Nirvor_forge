# algo_engine reference data: provenance

All domain data used by `algo_engine/` lives in this folder. The Python modules
contain no drug names, ICD-10 codes, specialties or interaction rules, and
`tests/test_algo_data.py` enforces this. `GET /api/algo/health` reports, for
each table, how many rows loaded, any missing columns, blank cells and data
gaps.

## Dataset labels

Tables with a `dataset` column tag every row:

| Label | Meaning |
|---|---|
| `fixture_demo` | Placeholder data carried over from the earlier hardcoded version of `algo_engine`. **Source unverified, not clinician-reviewed. Demo and testing only; not for clinical decisions.** |

The API passes the label through on every finding (`dataset`, `source`).
`/api/algo/assess` sets `provenance.contains_fixture_data` when a finding came
from fixture rows. Production data should use its own label (for example the
source database's name), with `source` citing the source and its licence.

## Files

| File | Required columns | Optional columns | Origin | Status |
|---|---|---|---|---|
| `interaction_edges.csv` | drug_a, drug_b, severity, explanation | dataset, source | 25 pairs moved unchanged from the old `_CURATED` list in `interaction_graph.py` | **fixture_demo**: replace with a licensed, cited interaction source |
| `icd10_links.csv` | icd10_code, target, edge_type | note, dataset, source | 12 links moved unchanged from the old `_ICD10_EDGES` list | **fixture_demo**. Codes are 3-character categories (`E11`, `N18`, …); lookups fall back from `E11.9` to `E11` |
| `icd10_specialties.csv` | icd10_code, specialty | condition, urgency, source | Copied from `icd10_crosswalk.csv` (ML Module 2, 22 codes) | `urgency` is **blank for all 22 rows** because none has been supplied. Routing falls back to `routine` and reports `urgency_source` |
| `care_network.csv` | source, target, cost | label, cost_class, dataset | The old `build_default_router()` graph, with specialty nodes for the union of the old list and the crosswalk's 13 specialties | **fixture_demo** costs (structural demo values, not measured travel or wait times) |
| `urgency_levels.csv` | label, rank, emergency_entry_multiplier, elective_multiplier | | The old hardcoded urgency table and cost multipliers in `routing_solver.py`, unchanged | Engine configuration |
| `severity_levels.csv` | label, rank | | The old hardcoded severity table, unchanged | Engine configuration |
| `salt_tokens.csv` | token, kind | | Salt, counter-ion and hydrate words. Each one appears in `medicines_clean.csv` generic names (tested) | Naming vocabulary only |
| `route_markers.csv` | marker, kind, route | | Parenthetical markers found in `medicines_clean.csv` generic names (tested) | Naming vocabulary. Routes are **reported only** and never used to hide an interaction |
| `ingredient_aliases.csv` | alias, canonical | note | Naming variants (INN/BAN/chemical names). Each canonical name exists in the dataset (tested) | Naming vocabulary only |

## Known data gaps (as of this version)

1. No clinically sourced interaction data: all 25 edges are `fixture_demo`.
2. No clinically sourced ICD-10 links: all 12 links are `fixture_demo`, and 7
   of the 8 codes are outside the matcher's 22-code set (`I10` is the only
   overlap). `E11.9`, `J45.909`, `J18.9` and `K21.9` match their category rows
   through the fallback to the code before the dot.
3. `icd10_specialties.csv` has no `urgency` values.
4. Care-network costs are demo values.

Filling any gap needs only CSV edits. The schema and integrity tests check the
new rows, so no code changes are needed.
