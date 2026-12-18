# ICD-10 Cleaning Report — `data/icd10_clean.csv`

Built by `scripts/clean_icd10.py`. Symptom text: Gretel *symptom_to_diagnosis* **train** split (Apache-2.0). Codes and descriptions: CMS ICD-10-CM FY2020 code list (US public domain). Label→code map: `data/icd10_crosswalk.csv`, validated against the CMS list on every run.

## Row accounting

| Stage | Rows |
|---|---:|
| Raw training descriptions loaded | 853 |
| Dropped: empty or fewer than 3 words | 0 |
| Dropped: duplicate (icd10_code, symptom_terms) | 4 |
| Final clean rows | 849 |

## Codes covered (22)

| Source label | ICD-10-CM | Official description | Specialty | Rows |
|---|---|---|---|---:|
| typhoid | `A01.00` | Typhoid fever, unspecified | Infectious Disease | 38 |
| dengue | `A90` | Dengue fever [classical dengue] | Infectious Disease | 40 |
| chicken pox | `B01.9` | Varicella without complication | Infectious Disease | 40 |
| fungal infection | `B36.9` | Superficial mycosis, unspecified | Dermatology | 39 |
| malaria | `B54` | Unspecified malaria | Infectious Disease | 40 |
| diabetes | `E11.9` | Type 2 diabetes mellitus without complications | Endocrinology | 40 |
| migraine | `G43.909` | Migraine, unspecified, not intractable, without status migrainosus | Neurology | 32 |
| hypertension | `I10` | Essential (primary) hypertension | Cardiology | 40 |
| varicose veins | `I83.819` | Varicose veins of unspecified lower extremity with pain | Vascular Surgery | 40 |
| common cold | `J00` | Acute nasopharyngitis [common cold] | Internal Medicine | 39 |
| pneumonia | `J18.9` | Pneumonia, unspecified organism | Pulmonology | 37 |
| allergy | `J30.9` | Allergic rhinitis, unspecified | Allergy & Immunology | 40 |
| bronchial asthma | `J45.909` | Unspecified asthma, uncomplicated | Pulmonology | 39 |
| gastroesophageal reflux disease | `K21.9` | Gastro-esophageal reflux disease without esophagitis | Gastroenterology | 39 |
| peptic ulcer disease | `K27.9` | Peptic ulcer, site unspecified, unspecified as acute or chronic, without hemorrhage or perforation | Gastroenterology | 37 |
| impetigo | `L01.00` | Impetigo, unspecified | Dermatology | 40 |
| psoriasis | `L40.9` | Psoriasis, unspecified | Dermatology | 40 |
| arthritis | `M13.0` | Polyarthritis, unspecified | Rheumatology | 40 |
| cervical spondylosis | `M47.812` | Spondylosis without myelopathy or radiculopathy, cervical region | Orthopedics | 39 |
| urinary tract infection | `N39.0` | Urinary tract infection, site not specified | Urology | 39 |
| jaundice | `R17` | Unspecified jaundice | Gastroenterology | 31 |
| drug reaction | `T88.7XXA` | Unspecified adverse effect of drug or medicament, initial encounter | Internal Medicine | 40 |

## Clinical / lay vocabulary bridge (`data/symptom_synonyms.csv`)

95 entries (medical_term: 57, lay_variant: 35, abbreviation: 3). 89 of 95 canonical phrases share at least one word with the training text, so they connect clinical shorthand (e.g. a medical term or abbreviation) to the everyday wording in the data. The matcher applies the same expansion to indexed rows and to queries. It is vocabulary only: no codes, no diagnosis rules.

## Verification checklist

- [x] Schema is exactly icd10_code, description, symptom_terms, specialty
- [x] Column names are lowercase snake_case
- [x] 0 nulls/blank values in any column
- [x] 0 duplicate rows
- [x] Every icd10_code is uppercase and well-formed
- [x] Every icd10_code exists and is billable in the CMS ICD-10-CM list
- [x] Every description equals the official CMS long description
- [x] One description and one specialty per code
- [x] Pure ASCII text
- [x] No HTML tags
- [x] No leading/trailing/double whitespace
- [x] Held-out test split not used
- [x] Synonym table has columns term, canonical, kind
- [x] Synonym terms are unique, lowercase ASCII, non-empty
- [x] Every synonym has a non-empty canonical phrase
- [x] Synonym kinds are medical_term / lay_variant / abbreviation
- [x] Synonym table contains no ICD-10 codes

Text rules are the same as Module 1 (`scripts/clean_data.py`): HTML unescape + tag strip, curly quotes/NBSP/µ/β transliterated, remaining non-ASCII removed, whitespace collapsed; symptom text lowercased.
