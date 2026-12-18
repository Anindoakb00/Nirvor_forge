# Nirvor_v_4 — ML & Data Pipeline (Urbana, `feat/urbana-ml-data`)

Two dataset-backed matchers feed the clinical engine (`algo_engine/`) clean inputs from patient intake:

| Module | Input | Output | Endpoint |
|---|---|---|---|
| **1. Prescription matcher** | noisy OCR line, e.g. `Montair l0mg` | `generic_name` (+ brand, strength, form, manufacturer) | `POST /api/forge/triage` |
| **2. ICD-10 matcher** | symptoms / triage note, e.g. `burning urination, frequent urge to urinate` | ranked `icd10_code` + official description + specialty | `POST /api/forge/icd10` |

## Results at a glance

| Check | Module 1 — prescriptions | Module 2 — ICD-10 |
|---|---|---|
| Data | 21,595 Bangladeshi medicines (CC0) | 849 symptom descriptions → 22 official ICD-10-CM codes |
| Acceptance test | **15 / 15 = 100% top-1** (target > 90%) | **22 cases: 86.4% top-1, 95.5% top-3** (targets > 75% / > 85%) |
| Unseen-data test | 1,000 synthetic OCR lines: 92–95% top-1 | **212 held-out descriptions: 91.0% top-1, 98.6% top-3** |
| Off-topic input | gibberish → `unknown` | 12 / 12 non-symptom texts → `unknown` |
| Speed | ~27 ms / line | ~5 ms / query (target < 50 ms) |
| Hardcoded domain strings in logic | 0 (AST test) | 0 ICD-10 codes, 0 clinical words (AST test) |
| Tests | 31 | 53 (+1 documented known miss) |

## Run it

```bash
pip install -r requirements.txt
python scripts/run_pipeline.py                 # both modules: data → clean → evaluate → 84 tests
python -m ml_engine.prescription_matcher "Cap. Nexurn 20"
python -m ml_engine.icd10_matcher "high fever, body ache, headache, pain behind eyes"
uvicorn ml_engine.triage_handler:app --port 8000
```

```bash
curl -X POST localhost:8000/api/forge/icd10 -H 'content-type: application/json' \
     -d '{"symptoms": "Pt c/o fever x3d, retro-orbital pain, myalgia, petechial rash", "top_k": 3}'
# -> A90 Dengue fever [classical dengue], Infectious Disease, confidence 0.93
```

Both endpoints return `status: "unknown"` instead of erroring when data files are missing or the text is empty or off-topic.

---

## Module 2 — Symptom → ICD-10 matcher (`ml_engine/icd10_matcher.py`)

### Data (`data/ICD10_PROVENANCE.md`, `data/ICD10_CLEANING_REPORT.md`)

- **Symptom text:** Gretel *symptom_to_diagnosis* (Apache-2.0), 1,065 real-language descriptions labelled with 22 diagnoses. The official **train** split (853) builds the index. The **test** split (212) is never used for building or tuning; it's only for the final score.
- **Codes:** CMS ICD-10-CM FY2020 code list (US public domain). Each code in `data/icd10_crosswalk.csv` is checked to exist and be billable, and its **official** long description is copied from the CMS list.
- **Vocabulary bridge:** `data/symptom_synonyms.csv` links clinical shorthand to everyday words (95 entries: myalgia → muscle pain, dysuria → painful burning urination, loose motions → diarrhea, giddiness → dizziness, …). It's data, not code.

Covered: dengue, typhoid, malaria, chicken pox, common cold, pneumonia, asthma, allergic rhinitis, GERD, peptic ulcer, jaundice, UTI, hypertension, diabetes, migraine, varicose veins, arthritis, cervical spondylosis, psoriasis, impetigo, fungal skin infection, drug reaction.

### How it works (plain English)

1. Every training description is a small "document" tagged with its ICD-10 code.
2. A new note is compared with every document in three ways:
   - **word overlap**, with common words like "I" or "have" ignored and rare clinical words weighted more (TF-IDF, single words and word pairs);
   - **partial-word overlap**, so typos and word forms still match (TF-IDF on 3–5 letter chunks);
   - **fuzzy token overlap** (RapidFuzz).
3. Each code's score is the average of its **3 closest** documents, like asking the 3 most similar past patients.
4. A softmax turns code scores into **confidences that sum to 1**. On the held-out test, a reported confidence is within about 4 points of the real accuracy (calibration error 0.044).
5. If the note has no symptom words, is mostly off-topic, or matches nothing closely, the answer is **`unknown`**.

The blend weights (0.45 / 0.45 / 0.10), the top-3 vote, the stemmer and the softmax temperature (0.02) were picked by **5-fold cross-validation on the training split only** (`scripts/tune_icd10.py` → `data/ICD10_TUNING.md`).

### Honest caveats

- **22 conditions only.** The open data has no gastroenteritis, influenza, COVID-19, TB, etc., so those notes get the nearest covered condition or `unknown`. To add a condition, add rows to the data; no code change is needed.
- **Code choice is a default, not clinician-reviewed:** e.g. "diabetes" → `E11.9` (type 2), "allergy" → `J30.9` (the source texts describe hay fever). Have a clinician check `data/icd10_crosswalk.csv`.
- **Known miss:** "itchy rash after starting a new medicine" doesn't reach drug reaction (`T88.7XXA`) in the top 3, because the source's drug-reaction examples are mostly not about skin. The test suite records this as a documented miss.
- The spec's short example `burning urination and lower abdominal pain` ranks UTI **second** behind jaundice: most UTI training texts say "pee a lot" rather than "burning", while jaundice texts mention "urine" and "abdominal pain". With one more symptom (`…, frequent urge to urinate`) UTI is first at 99%.
- The source's "allergy" examples include asthma-like texts ("I have asthma, and I get wheezing…"), so a wheeze-only note
  can rank allergic rhinitis (`J30.9`) first with asthma (`J45.909`) second. Adding cough or mucus puts asthma first.
- Suggestions support clinical triage; they are not a diagnosis.

---

## Module 1 — Prescription matcher (`ml_engine/prescription_matcher.py`)

Turns a messy OCR'd prescription line into a verified medicine record using 21,595 Bangladeshi products.

1. **Does the text look or sound like this name?** Levenshtein (whole name and prefix, since doctors abbreviate), word overlap, and Double Metaphone. OCR mix-ups are repaired first: `l0` → `10`, `5OO` → `500`, `Nap4` → `Napa`, `rn` ↔ `m`.
2. **How common is this medicine in Bangladesh?** The Bayesian prior from `generic_priors.csv` breaks near-ties.
3. **Does the brand come in the strength/form written?** `Monas 4` picks the 4 mg chewable, `Monas 10` the 10 mg tablet.

```
score = 20 × (similarity − 1)  +  0.5 × log P(generic)  +  strength/form fit
```

Caveats:
- The roadmap's Hugging Face source was replaced by its listed backup, the Kaggle CC0 "Assorted Medicine Dataset of Bangladesh". It has 21,714 raw rows, not the estimated ~23k.
- The Paracetamol prior is 0.94%, not 4–5%, because antibiotics have more product variants (EDA §6).
- The 15 acceptance cases were written by us, so the synthetic test is the fairer number.

---

## Files

```
data/
  medicines_raw.csv, PROVENANCE.md, medicines_clean.csv, CLEANING_REPORT.md,
  EDA_SUMMARY.md, eda_charts/*.png, generic_priors.csv                    ← Module 1
  raw_icd10/ (CMS code list, Gretel train/test), ICD10_PROVENANCE.md,
  icd10_crosswalk.csv, symptom_synonyms.csv, icd10_clean.csv,
  ICD10_CLEANING_REPORT.md, ICD10_TUNING.md                               ← Module 2
ml_engine/
  prescription_matcher.py, evaluate.py, eval_cases.json, evaluation_results.json
  icd10_matcher.py, evaluate_icd10.py, icd10_eval_cases.json, icd10_evaluation_results.json
  triage_handler.py        POST /api/forge/triage + POST /api/forge/icd10 (+ optional FastAPI app)
scripts/                   clean_data.py, eda.py, build_priors.py, fetch_icd10_data.py,
                           clean_icd10.py, tune_icd10.py, run_pipeline.py
tests/                     test_prescription_matcher.py, test_icd10_matcher.py
```

## Putting it into the Nirvor_v_4 repo

```bash
cd Nirvor_v_4 && git checkout feat/urbana-ml-data
# unzip this package into the repo root (overwrite when asked)
pip install -r requirements.txt && python scripts/run_pipeline.py
git add data ml_engine scripts tests requirements.txt pytest.ini .gitignore README.md
git commit -m "ML Module 2: symptom-to-ICD-10 matcher + /api/forge/icd10"
git push -u origin feat/urbana-ml-data
```

If the backend isn't Python, run the matchers as a sidecar (`uvicorn ml_engine.triage_handler:app`) and proxy
`/api/forge/triage` and `/api/forge/icd10` to it.
