# EDA Summary — Bangladesh Medicine Dataset

Source: `data/medicines_clean.csv` (built by `scripts/clean_data.py` from `data/medicines_raw.csv`). Regenerate with `python scripts/eda.py`.

## 1. Headline metrics

| Metric | Value |
|---|---:|
| Total clean rows (product SKUs) | 21,595 |
| Unique brand names | 13,929 |
| Unique generic names | 1,661 |
| Unique manufacturers | 231 |
| Unique dosage forms | 112 |
| Rows with strength = 'unknown' | 844 |
| Combination products (generic contains ' + ') | 3,746 |

> One row = one marketed product (brand × strength × dosage form). A generic's count therefore measures how many products exist for it in the Bangladesh market, which is the empirical basis for the Step 6 priors.

## 2. Top 20 generic compounds

![Top 20 generics](eda_charts/top20_generics.png)

| rank | generic | records | unique_brands | manufacturers | share_% | cumulative_% |
|---:|---|---:|---:|---:|---:|---:|
| 1 | Cefixime Trihydrate | 340 | 146 | 103 | 1.57 | 1.57 |
| 2 | Cephradine | 310 | 126 | 90 | 1.44 | 3.01 |
| 3 | Ceftriaxone Sodium | 295 | 56 | 55 | 1.37 | 4.38 |
| 4 | Cefuroxime Axetil | 278 | 88 | 80 | 1.29 | 5.66 |
| 5 | Azithromycin Dihydrate | 274 | 121 | 119 | 1.27 | 6.93 |
| 6 | Ciprofloxacin | 260 | 130 | 111 | 1.20 | 8.14 |
| 7 | Esomeprazole | 255 | 94 | 92 | 1.18 | 9.32 |
| 8 | Omeprazole | 235 | 133 | 124 | 1.09 | 10.41 |
| 9 | Amoxicillin Trihydrate | 226 | 85 | 66 | 1.05 | 11.45 |
| 10 | Paracetamol | 217 | 116 | 85 | 1.00 | 12.46 |
| 11 | Flucloxacillin Sodium | 212 | 92 | 74 | 0.98 | 13.44 |
| 12 | Ketorolac Tromethamine | 204 | 113 | 109 | 0.94 | 14.38 |
| 13 | Domperidone Maleate | 204 | 108 | 103 | 0.94 | 15.33 |
| 14 | Fluconazole | 199 | 89 | 89 | 0.92 | 16.25 |
| 15 | Montelukast Sodium | 195 | 93 | 83 | 0.90 | 17.15 |
| 16 | Fexofenadine Hydrochloride | 193 | 80 | 77 | 0.89 | 18.05 |
| 17 | Metformin Hydrochloride | 189 | 105 | 76 | 0.88 | 18.92 |
| 18 | Pregabalin | 187 | 61 | 53 | 0.87 | 19.79 |
| 19 | Metronidazole | 177 | 89 | 88 | 0.82 | 20.61 |
| 20 | Diclofenac Sodium | 174 | 130 | 79 | 0.81 | 21.41 |

The top 20 generics cover **21.4%** of all products. Antibiotics dominate (cephalosporins, azithromycin, ciprofloxacin, amoxicillin, flucloxacillin), with proton-pump inhibitors (esomeprazole, omeprazole) and paracetamol close behind.

### Active ingredients counted inside combinations too

Splitting combination generics on ` + ` shows how often an ingredient appears anywhere:

| ingredient | rows_containing | share_% |
|---|---:|---:|
| Cefuroxime Axetil | 427 | 1.98 |
| Metformin Hydrochloride | 386 | 1.79 |
| Paracetamol | 351 | 1.63 |
| Cefixime Trihydrate | 340 | 1.57 |
| Cephradine | 310 | 1.44 |
| Ceftriaxone Sodium | 295 | 1.37 |
| Amlodipine Besilate | 293 | 1.36 |
| Ciprofloxacin | 282 | 1.31 |
| Azithromycin Dihydrate | 274 | 1.27 |
| Esomeprazole | 257 | 1.19 |
| Vitamin D3 | 253 | 1.17 |
| Omeprazole | 235 | 1.09 |
| Clavulanic Acid | 227 | 1.05 |
| Amoxicillin Trihydrate | 226 | 1.05 |
| Diclofenac Sodium | 213 | 0.99 |

## 3. Brand ↔ generic cardinality and skew

| distribution | mean | median | p90 | max | skewness |
|---|---:|---:|---:|---:|---:|
| SKUs per generic | 13.00 | 4.00 | 29.00 | 340 | 5.57 |
| Brands per generic | 8.57 | 3.00 | 20.00 | 146 | 4.33 |
| SKUs per brand | 1.55 | 1.00 | 3.00 | 9 | 2.40 |
| Generics per brand name | 1.02 | 1.00 | 1.00 | 4 | 8.09 |

- **Gini coefficient** of products-per-generic: **0.727** (0 = perfectly even, 1 = all in one generic).
- **450 generics (27.1%) appear in exactly one product** — the long tail that needs Laplace smoothing so the matcher never assigns them zero probability.
- The top 10% of generics account for **62.4%** of products.
- **274 brand names (2.0%) map to more than one generic** — usually a different formulation of the same family, sometimes the same name used by two companies. Those are the cases where strength/form tokens and priors must break the tie.

Most ambiguous brand names:

- **Acerux** → Acyclovir (Injection); Acyclovir (Ophthalmic); Acyclovir (Oral); Acyclovir (Topical)
- **Clindax** → Clindamycin; Clindamycin (Lotion); Clindamycin (Vaginal Cream)
- **Clovir** → Acyclovir (Ophthalmic); Acyclovir (Oral); Acyclovir (Topical)
- **Moxibac** → Moxifloxacin Hydrochloride (Injection); Moxifloxacin Hydrochloride (Ophthalmic); Moxifloxacin Hydrochloride (Tablet)
- **Trialon** → Triamcinolone Acetonide (Injection); Triamcinolone Acetonide (Nasal Spray); Triamcinolone Acetonide (Topical)

![Distribution of products per generic](eda_charts/skus_per_generic_hist.png)

## 4. Dosage forms and routes

![Routes](eda_charts/routes.png)

| route | records |
|---|---:|
| Oral solid | 13,393 |
| Oral liquid / powder | 3,280 |
| Injectable | 2,402 |
| Ophthalmic / Ear / Nasal | 1,102 |
| Topical / Skin | 1,085 |
| Inhaled | 248 |
| Rectal / Vaginal | 85 |

![Dosage forms](eda_charts/dosage_forms.png)

## 5. Manufacturers (top 10)

| manufacturer | records | share_% |
|---|---:|---:|
| Incepta Pharmaceuticals Ltd. | 1,174 | 5.44 |
| Opsonin Pharma Ltd. | 900 | 4.17 |
| Square Pharmaceuticals Ltd. | 897 | 4.15 |
| Beximco Pharmaceuticals Ltd. | 695 | 3.22 |
| ACME Laboratories Ltd. | 690 | 3.20 |
| Drug International Ltd. | 674 | 3.12 |
| ACI Limited | 672 | 3.11 |
| Eskayef Pharmaceuticals Ltd. | 655 | 3.03 |
| Aristopharma Ltd. | 511 | 2.37 |
| Renata Limited | 499 | 2.31 |

## 6. Implications for the Bayesian prior (Step 6)

- **Paracetamol single-ingredient share is 1.00%** (217 products); counting every product that contains paracetamol it is 1.63% (351). The roadmap's 4–5% estimate does not hold for this dataset: SKU counts favour antibiotics with many injectable and suspension variants. The prior is still computed exactly as specified; the top of the prior table is Cefixime Trihydrate, Cephradine, Ceftriaxone Sodium, Cefuroxime Axetil, Azithromycin Dihydrate.
- The distribution is heavily right-skewed, so raw frequencies would let common generics overwhelm a close string match. The matcher therefore uses the **log prior as a small tie-breaker weight**, not as the main signal.
- Laplace +1 smoothing lifts every one-product generic off zero.
