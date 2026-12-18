# Module 2 Data Provenance — `data/raw_icd10/`

| File | Rows | SHA-256 | Matches verified copy | Source |
|---|---:|---|---|---|
| `symptom_to_diagnosis_train.jsonl` | 853 | `3c3f389c44b74339…` | yes | Hugging Face (canonical): https://huggingface.co/datasets/gretelai/symptom_to_diagnosis |
| `symptom_to_diagnosis_test.jsonl` | 212 | `bea5c9b593871690…` | yes | Hugging Face (canonical): https://huggingface.co/datasets/gretelai/symptom_to_diagnosis |
| `icd10cm_2020_cms.csv` | 94,765 | `cd5fbd4db8ff7e98…` | yes | https://github.com/Bobrovskiy/ICD-10-CSV (2020/diagnosis.csv), converted from cms.gov FY2020 files |

Fetched/checked: 2026-12-17T13:56:58Z

## Licences

- **Gretel `symptom_to_diagnosis`** — Apache-2.0 (https://huggingface.co/datasets/gretelai/symptom_to_diagnosis). 1,065 first-person symptom descriptions, 22 diagnoses; official split 853 train / 212 test. Only **train** is indexed; **test** is held out for evaluation.
- **ICD-10-CM FY2020 code titles** — published by CMS/CDC (US government work, public domain). Used to validate every code and to supply the official description.
- **`data/icd10_crosswalk.csv`** and **`data/symptom_synonyms.csv`** — curated for this project; every code is checked against the CMS list on each pipeline run. The mapping is a reasonable default, **not** a clinician-reviewed coding standard.

## Not used, and why

- Kaggle *Disease Symptom Prediction* (itachi9604): licence not stated on Kaggle; the author's GitHub copy is GPL-3.0.
- NVIDIA GenerativeAIExamples copy of the Gretel data: redistributed under NVIDIA's non-commercial asset licence.
