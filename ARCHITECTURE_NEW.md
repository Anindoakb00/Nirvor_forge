# Nirvor_forge_v-2 — Updated Architecture (AI Context)

> Use this file to onboard a new AI/dev. It maps every folder, every important file, what the code does, and all HTTP endpoints. Root: `C:\Users\Anindo\PycharmProjects\Nirvor_forge_v-2`.
> Old canonical doc: `ARCHITECTURE.md` (2026-12-17) is still correct on pattern but outdated on routes/host/scopes — see §8.

## 0. How to feed this to another AI

Paste this whole file + ask: "Implement X in this repo. Respect file ownership below. Do not add hardcoded drug strings. Keep structured `{ok:false}` errors, never raise 500."

## 1. One-line summary

Pattern: **Client-Server + Backend-for-Frontend (BFF) + shared framework-agnostic ML core.**

```text
Jira Cloud issue page
 └─ Nirvor_forge (Forge Node app: UI + resolver BFF)
      └─ HTTPS POST /api/forge/triage + /api/algo/assess
            └─ Nirvor_v_4 (FastAPI service)
                  ├─ ml_engine (Module 1 prescription + Module 2 ICD-10 matchers)
                  └─ algo_engine (DSA: normalize/interact/outbreak/route/trie)
```

Forge never runs Python. All matching lives in Python, called over allow-listed HTTPS. Both HTTP layers are stateless; only long-lived state is the in-memory matcher singleton.

## 2. Repo map (three trees)

```text
Nirvor_forge_v-2/
├── ARCHITECTURE.md              # old canonical (2026-12-17)
├── ARCHITECTURE_NEW.md          # this file
├── README.md                    # live host = https://nirvor-forge.vercel.app, NCT-1 proof
├── Nirvor_forge/                # Forge Jira panel (Node 24)
│   ├── manifest.yml, package.json, AGENTS.md, README.md
│   └── src/index.js, src/resolvers/index.js, src/frontend/index.jsx
│   └── src/ml/                  # Module-1-only copy (vendored, hardened)
├── Nirvor_v_4/                  # FastAPI service + DSA engine
│   ├── app/main.py + app/static/ (dashboard)
│   ├── algo_engine/*.py + algo_engine/data/*.csv
│   ├── src/ml/                  # Module-1-only copy (identical to Nirvor_forge/src/ml)
│   └── tests/test_algo_*.py, test_dashboard.py, test_triage_api.py
└── src/ml/new outputs/          # FULL pipeline superset (Module 1 + Module 2 ICD-10)
    ├── ml_engine/ (prescription_matcher, triage_handler, icd10_matcher, evaluate*)
    ├── scripts/ (clean_data, clean_icd10, eda, build_priors, fetch_icd10, tune_icd10, run_pipeline)
    ├── data/ + data/raw_icd10/ + tests/
```

Key fact: `src/ml/new outputs/` is the newest/fullest ML code. `Nirvor_forge/src/ml/` and `Nirvor_v_4/src/ml/` are identical Module-1-only snapshots with runtime hardening (`resolve_data_dir`, pandas/rapidfuzz fallbacks).

Live host is `https://nirvor-forge.vercel.app` (not Render/Fly/VPS placeholders in old doc).

## 3. Nirvor_forge — Forge Jira panel (Node, serverless)

Stack: Node 24, arm64, 256MB (`manifest.yml`), `@forge/react` UI Kit only, `@forge/resolver`, `@forge/api`, `@forge/kvs`.

- `Nirvor_forge/manifest.yml` — Declares `jira:issuePanel nirvor-forge-hello-world-issue-panel` (resource `main=src/frontend/index.jsx`, resolver `index.handler`, native render, title Nirvor_forge). Egress allow-list `https://nirvor-forge.vercel.app`. Scope `storage:app`. Runtime nodejs24.x.
- `Nirvor_forge/src/index.js` — Entry shim: `export { handler } from './resolvers'`. Manifest `resolver:index.handler` lands here.
- `Nirvor_forge/src/resolvers/index.js` — BFF resolver `triagePrescription`. Helpers: `fetchAlgo(baseUrl,path,body)` (8s abort, null-on-fail); `cleanIcd10Codes(raw)`; `updateOutbreakHistory(issueKey,codes)` (KVS key `nirvor-outbreak-history-v1`, 500-issue cap, returns `{icd10_code,timestamp,region}[]`); `legacyAlgoInsights()`. Flow: reads `NIRVOR_TRIAGE_API_URL` per-invoke + Jira issue key, `POST /api/forge/triage` (15s timeout), then `POST /api/algo/assess` (or legacy fallback). Returns `{ok,matcher_ready,load_error,count,entities[],algo{available,mode,interactions,duplicates,conditions,signals,queue,skipped,provenance,dataGaps,trackedCases}}`, never throws to UI — errors become `{ok:false,error}`.
- `Nirvor_forge/src/frontend/index.jsx` — UI Kit panel. State: `prescriptionText, icd10Text, result, error, isLoading, selectedTab`. Actions: `runTriage` via `invoke('triagePrescription')`, `loadSample(SAMPLE_TEXT)`, `clearAll`. Renders: textareas, `All/Matched/Needs Review` tabs, `DynamicTable` rows (OCR input/matched medicine/strength-form/confidence/status), `ProvenanceBanner`, `AlgoInsights` (conflicts/duplicates/conditions/signals/queue). Helpers: `cleanValue, confidenceRatio, displayName, buildRows`, severity/progress appearances. No raw `div/Table` — UI Kit only per `AGENTS.md`.
- `Nirvor_forge/package.json` — `jira-issue-panel-ui-kit`, deps `@forge/api,@forge/bridge,@forge/kvs,@forge/react,@forge/resolver,react`, `lint=eslint src/**`.
- `Nirvor_forge/AGENTS.md` — Agent rules (vanilla JS, verbose comments, UI Kit import rules, per-invoke env reads, forge CLI deploy/tunnel). Not runtime.
- `Nirvor_forge/README.md` — Quickstart: paste OCR, matched vs 21,595-SKU set, deploy env + egress edit + lint/deploy/install.

## 4. Nirvor_v_4 — FastAPI service + DSA engine (Python >=3.11)

Run: `uv run uvicorn app.main:app --port 8000` from `Nirvor_v_4/`. Deps: `fastapi, uvicorn, pandas, rapidfuzz, metaphone` (`pyproject.toml`, `requirements.txt`).

### 4.1 `app/main.py` — HTTP adapter (thin, never 500s)

ML root resolve order: `$NIRVOR_ML_ROOT` → `<root>/src/ml` → `../Nirvor_forge/src/ml`. Inserts on `sys.path`. Imports `ml_engine.triage_handler` + `algo_engine.router` with optional-degrade (boot continues, endpoints report `load_error`).
Static mount `/static`, `GET /` serves dashboard.

| Method + path | Handler / purpose | Req → Res |
|---|---|---|
| `GET /` | `FileResponse app/static/index.html` dashboard | — → HTML |
| `GET /healthz` | liveness | — → `{ok,service}` |
| `GET /api/forge/health` | matcher readiness | — → `{ready,load_error,rows,ml_root}` |
| `POST /api/forge/triage` | `handle_triage_request` | `{lines[]\|text,top_k}` → `{ok,matcher_ready,count,entities[]}` |
| `GET /api/algo/health` | engine stats + `data_report` | — → component stats |
| `POST /api/algo/assess` | `assess()` full pipeline | entities+codes+history → interactions/duplicates/conditions/queue/outbreak |
| `POST /api/algo/normalize` | normalize generics (max 200) | `{generics}` → normalized |
| `POST /api/algo/interactions` | conflicts + optional BFS path + ICD edges | generics/entities → `{conflicts,duplicates}` |
| `POST /api/algo/outbreak` | stateless history or in-memory record+signals | history → signals |
| `POST /api/algo/route` | referral route / queue rank | icd10/start/target/cases → route |
| `GET /api/algo/autocomplete` | trie prefix | `?prefix&limit` → suggestions |

`RequestValidationError` mapped to structured `{ok:false}`, never 422/500.

### 4.2 `app/static/` — vanilla dashboard (no build)

- `index.html` — two views: Triage workspace + System status.
- `app.js` — same-origin `fetch` only; `run/clear/sample`, topK 1/3/5/10, results table, `GET /healthz + /api/forge/health` status cards. Helpers mirror Forge UI (`clean, ratio, displayName`).
- `styles.css` — styling (present, not logic).

### 4.3 `algo_engine/` — deterministic DSA layer (no clinical facts in code)

- `assess.py` — `assess(payload,graph,router)`: verification gate (only `matched`+known generic → interactions, rest `skipped_unverified`), `check_interactions`, per-code ICD links + Dijkstra referral (default `primary_care`), `rank_triage_queue(explain)`, stateless Poisson outbreak, `provenance{...contains_fixture_data}+data_gaps`. Caps: 50 entities / 10 codes / 5000 history. Never raises.
- `data_loader.py` — `DATA_DIR=algo_engine/data` (+`$NIRVOR_ALGO_DATA_DIR`). `TableSchema` + `SCHEMAS` for 9 CSVs. `load_table/load_rank_table/data_report`. Only CSV reader.
- `interaction_graph.py` — `InteractionGraph`: `add_interaction` (undirected, severity rank), `check_interactions→{conflicts,duplicates,ingredients,unknown}`, `find_interaction_path` BFS, `get_icd10_edges` (exact then pre-dot), `build_default_graph→DEFAULT_GRAPH`.
- `normalizer.py` — `IngredientNormalizer`: strip `[brackets]`, record `(routes)`, split combos, remove `salt_tokens`, apply `ingredient_aliases`. Vocab purely from CSVs.
- `outbreak_detector.py` — `OutbreakDetector` (deque+Counter): `record_case`, `get_top_signals(window/baseline → spike_ratio, expected, Poisson p, score=-log10(p) cap 12, significant p<0.05)`, `detect_signals()` stateless wrapper.
- `routing_solver.py` — `ReferralRouter` Dijkstra with urgency cost multipliers: `compute_referral_route`, `route_for_icd10` (request>CSV>routine), `rank_triage_queue(score=sev*10+urg*5+(1-conf)*5)`.
- `trie_index.py` — `MedicineTrie` char trie from `medicines_clean.csv` (brand+generic), `get_default_trie` singleton. Serves autocomplete.
- `router.py` — `APIRouter /api/algo` wiring above; all `{ok:false}` on bad input, no external calls.
- `algo_engine/data/` — `interaction_edges.csv` (25 fixture_demo rows), `icd10_links.csv` (12), `icd10_specialties.csv` (22 codes), `care_network.csv` (demo costs), `severity_levels/urgency_levels/route_markers/salt_tokens/ingredient_aliases.csv` + `PROVENANCE.md` (flags `fixture_demo=unverified`, CSV-only fixes need no code change).

## 5. ML pipeline — `src/ml/new outputs/` (superset, Module 1+2)

Pipeline order: `fetch → clean → eda/build_priors (+tune for ICD) → matcher (runtime) → triage_handler → evaluate → pytest`. `run_pipeline.py` runs M1 `clean→eda→priors→evaluate`, M2 `fetch→clean→evaluate (+--tune)`.

- `ml_engine/__init__.py` — empty package marker.
- `ml_engine/prescription_matcher.py` — `parse_line` (OCR repair `l0→10, 5OO→500, Nap4→Napa`, `Tab./Syp.` form tokens; unit/form vocab only, zero drug strings) + `PrescriptionMatcher` (4-channel rapidfuzz WRatio/ratio/partial/phonetic, `string_similarity=0.5 edit+0.25 token+0.25 metaphone`, Bayesian `score=20*(sim-1)+0.5*logP(generic)+strength/form fit`, softmax confidence, `MIN_SIM 0.62` → `unknown`). `get_matcher()` singleton, env `NIRVOR_DATA_DIR/_MEDICINES/_PRIORS`. B/C copies add `resolve_data_dir()` + pandas/rapidfuzz fallbacks + flat-prior tolerance.
- `ml_engine/triage_handler.py` — `handle_triage_request({lines}|{text},top_k)→{ok,matcher_ready,load_error,count,entities[{input,status,brand,generic,strength,form,manufacturer,confidence,matched_on,reason,alternatives}]}` (`MAX_LINES 50`, list-prefix/header cleaning). Also `handle_icd10_request` in full copy. Optional FastAPI app `/forge/triage|/forge/icd10|/forge/health`.
- `ml_engine/icd10_matcher.py` (full copy only) — `ICD10Matcher` over `icd10_clean.csv` (849 rows/22 codes). `Params w_word .45/w_char .45/w_fuzz .1/top_m 3/T .02/min_sim .2`, word+char TF-IDF + fuzz + synonym expansion, softmax, `unknown` on no-coverage. ~5ms/query.
- `ml_engine/evaluate.py` — 15-case acceptance (>0.90) + synthetic OCR-noise stress → `evaluation_results.json` (15/15 PASS).
- `ml_engine/evaluate_icd10.py` (full only) — 22 acceptance + 212 held-out + negatives + speed/calibration → `icd10_evaluation_results.json` (86.4% top-1 / 95.5% top-3, held-out 91.0% top-1).
- `scripts/clean_data.py` — raw 21,714×10 → `medicines_clean.csv` 21,595×5 (`brand,generic,strength,form,manufacturer`, dedupe 117, impute unknown, ASCII/HTML fix) + `CLEANING_REPORT.md`.
- `scripts/clean_icd10.py` (full only) — 853 train → 849 rows/22 codes vs CMS + `ICD10_CLEANING_REPORT.md`.
- `scripts/eda.py` — metrics, top-20 generics, Gini 0.727, 4 PNGs → `EDA_SUMMARY.md`.
- `scripts/build_priors.py` — Laplace alpha=1 `P(generic)` → `generic_priors.csv` (1,661 rows, sums to 1).
- `scripts/fetch_icd10_data.py` (full only) — HF Gretel train/test + CMS 2020 → `raw_icd10/` + `ICD10_PROVENANCE.md` (SHA256).
- `scripts/tune_icd10.py` (full only) — 5-fold CV grid → `ICD10_TUNING.md` (winner light/0.45/0.45/0.1/m3/T0.02).
- `scripts/run_pipeline.py` — orchestrator above + pytest.
- `tests/test_prescription_matcher.py` — schema, priors sum, parse, 15 acceptance, strength/confidence/gibberish, AST zero-hardcoded-drugs, fallbacks, handler contract.
- `tests/test_icd10_matcher.py` (full only) — schema, billable-code, leak-check, >0.75 top1/>0.85 top3, 1 xfail (id16), speed<50ms, synonym-less, handler contract.
- Configs: `requirements.txt` (full adds sklearn/matplotlib/pyarrow/snowball), `pyproject.toml` (`nirvor-ml 1.0.0`), `pytest.ini` (`testpaths=tests pythonpath=..`).
- Docs/data: `README.md` (modules + caveats: 22 conditions only, crosswalk not clinician-reviewed), `CLEANING_REPORT/EDA_SUMMARY/PROVENANCE/ICD10_*.md`, `eval_cases.json` (15 OCR), `icd10_eval_cases.json` (22+12 negatives), `generic_priors.csv`, `medicines_clean.csv`, `icd10_clean.csv`, `icd10_crosswalk.csv`, `symptom_synonyms.csv`, `raw_icd10/*`, `eda_charts/*.png`. Notebook `nirvor_v4_ml_pipeline.ipynb` in all three (exploratory, not runtime).

Vendored `Nirvor_forge/src/ml/` + `Nirvor_v_4/src/ml/` = Module-1-only + hardening (`resolve_data_dir`, `test_path_resolution.py`).

## 6. Request/response shapes (copy for AI)

Triage in: `{text:"Tab. Seclo 20mg\nNapa Extra", top_k:3}` or `{lines:[...]}`. Out: `{ok:true,matcher_ready:true,count:2,entities:[{input,status:"matched|unknown",brand,generic,strength,form,manufacturer,confidence:0.93,matched_on:"brand",alternatives:[...]}]}`. `zzqqxx` → `{status:"unknown",confidence:0}`.
Algo assess in: `{entities[],icd10_codes[],history[],window_hours,baseline_windows,urgency}`. Out: `{ok,verified_count,skipped_unverified,interactions,duplicates,conditions,queue,outbreak,provenance,data_gaps}`.

## 7. Env, run, test

- Forge: `NIRVOR_TRIAGE_API_URL=https://nirvor-forge.vercel.app`, egress edit in `manifest.yml`, `npm run lint`, `forge deploy/install/tunnel`.
- API: `NIRVOR_ML_ROOT` (override), `NIRVOR_ALGO_DATA_DIR` (override). `uv run uvicorn app.main:app --port 8000`, `uv run pytest` (`Nirvor_v_4/tests`: triage/algo_data/algo_engine/dashboard; ML: prescription/icd10/path_resolution).
- Zero-drug-strings rule: matcher must derive brands/generics only from CSVs.

## 8. What changed vs old ARCHITECTURE.md (for AI)

Old doc misses: `app/static` dashboard, all `/api/algo/*`, vendored `src/ml` copies, `src/ml/new outputs` Module-2, `uv.lock`, algo/dashboard tests, `storage:app` scope + vercel egress, `GET /` route (claims 3 routes). Host is vercel, not generic. Test counts (43+9) predate new suites. Use this file as truth.


