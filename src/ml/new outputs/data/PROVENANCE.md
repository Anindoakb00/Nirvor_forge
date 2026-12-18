# Dataset Provenance — `data/medicines_raw.csv`

| Field | Value |
|---|---|
| Dataset | Assorted Medicine Dataset of Bangladesh (`medicine.csv`), scraped from medex.com.bd |
| Canonical source | https://www.kaggle.com/datasets/ahmedshahriarsakib/assorted-medicine-dataset-of-bangladesh |
| License | CC0 (Public Domain) |
| File actually loaded | Kaggle input: `/kaggle/input/datasets/ahmedshahriarsakib/assorted-medicine-dataset-of-bangladesh/medicine.csv` |
| SHA-256 | `fa0767285719e093b124a2e68958e86afab9619e499a79e466024f095b0b8791` |
| Loaded at | 2026-12-17T13:55:56Z |
| Encoding / delimiter | UTF-8 / comma |
| Raw row count | **21,714** |
| Raw columns (10) | brand id, brand name, type, slug, dosage form, generic, strength, manufacturer, package container, Package Size |
| Unique generics (raw) | 1,661 |
| Unique manufacturers (raw) | 232 |

The Kaggle file and the public GitHub mirror contain identical data (`pandas.DataFrame.equals` -> True);
their SHA-256 values differ only because of line endings. Roadmap primary source (Hugging Face
`Mahadih534/all-Bangladeshi-medicines`) was replaced by this dataset, the roadmap's listed backup.
