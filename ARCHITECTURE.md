# Nirvor — Architecture & Deployment (canonical)

> **This is the single canonical architecture document for Hack_Forge.** There are no `ARCHITECTURE_2.md` / `ARCHITECTURE_3.md` files; per-repo READMEs (`Nirvor_forge/README.md`, `Nirvor_v_4/README.md`) are quickstart pointers to this file. Last reconciled: 2026-12-17 (post-hardening pass).
>
> Two-codebase system: a Jira issue panel that triages OCR prescription text, plus a Python service that matches each line against the Bangladesh medicine dataset. The ML engine is shared — Forge never runs Python; `Nirvor_v_4` hosts it over HTTP.

---

## 1. One-Line Summary

**Pattern: Client-Server with a Backend-for-Frontend (BFF) proxy + a shared, framework-agnostic core library.**

```
Jira (Atlassian Cloud)
  └─ Nirvor_forge  (Forge serverless app — UI + resolver)
        └─ HTTPS POST /api/forge/triage
              └─ Nirvor_v_4  (FastAPI microservice)
                    └─ ml_engine (PrescriptionMatcher — Bayesian fuzzy matcher)
                          └─ data/*.csv (flat-file dataset, ~21.6k rows)
```

The Forge resolver is the BFF: it owns Jira auth context, validates payloads, maps errors into a UI-friendly shape, and hides the internal API behind one `invoke('triagePrescription')` call. The matcher knows nothing about HTTP, Jira, or Forge — it is pure Python + pandas.

---

## 2. System Context

```text
┌────────────────────────────── Atlassian Cloud (Forge runtime) ──────────────────────────────┐
│  Jira issue page                                                                             │
│    └─ jira:issuePanel (manifest.yml)                                                         │
│          └─ src/frontend/index.jsx  ── invoke('triagePrescription') ──►  src/resolvers/       │
│               (@forge/react UI Kit)                                      index.js (Resolver) │
│                                                                               │               │
└───────────────────────────────────────────────────────────────────────────────┼───────────────┘
                                                                                │ fetch()
                                                                                │ NIRVOR_TRIAGE_API_URL
                                                                                ▼
┌───────────────────────────────────────────────────────────────────────────────────────────────┐
│  Public HTTPS host (e.g. Render / Fly / VPS)                                                  │
│    Nirvor_v_4 — FastAPI (app/main.py)                                                         │
│      GET  /healthz                liveness                                                    │
│      GET  /api/forge/health       matcher readiness + row count                               │
│      POST /api/forge/triage       lines[] | text + top_k  →  entities[]                       │
│          └─ ml_engine.triage_handler.handle_triage_request()   (framework-agnostic)           │
│          └─ ml_engine.prescription_matcher.PrescriptionMatcher (singleton, ~22k rows cached)  │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
         ▲
         │ resolved via NIRVOR_ML_ROOT > src/ml > ../Nirvor_forge/src/ml  (default)
         │
┌────────┴──────────────────────────────────────────────────────────────────────────────────────┐
│  Nirvor_forge/src/ml/  — single source of truth for the ML engine                             │
│    ml_engine/   prescription_matcher.py · triage_handler.py · evaluate.py                     │
│    data/        medicines_clean.csv (21,595 SKUs) · generic_priors.csv (1,661 generics)        │
│    scripts/     clean_data.py → eda.py → build_priors.py  (offline build pipeline)            │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Why two repos?** Forge functions are Node-only and sandboxed (no Python, tiny memory). The matcher needs pandas + rapidfuzz + a 20k-row CSV in memory, so it lives outside Forge and is called over an allow-listed HTTPS egress.

---

## 3. Architectural Style

| Layer | Style | Where |
|---|---|---|
| **Overall** | Two-tier Client-Server + Adapter/BFF | `Nirvor_forge` ⇄ `Nirvor_v_4` |
| **Forge app** | Serverless Module (declarative `manifest.yml`) | `Nirvor_forge/manifest.yml`, `src/` |
| **API service** | Layered / Hexagonal (thin HTTP adapter over a pure domain core) | `Nirvor_v_4/app/main.py` → `ml_engine/` |
| **ML engine** | Modular Monolith Library (single package, no framework coupling) | `Nirvor_forge/src/ml/ml_engine/` |
| **Data** | Flat-file / Embedded Dataset + Offline ETL | `src/ml/data/`, `src/ml/scripts/` |
| **Frontend** | Component-based UI (Forge UI Kit reconciler) | `src/frontend/index.jsx` |

This is **not** microservices in the general sense — it is one UI + one service + one shared library. The library is the seam that keeps the system testable without HTTP and portable if the host changes.

### Key design decisions

1. **Single source of truth for ML.** `ml_engine` lives once in `Nirvor_forge/src/ml/`. `Nirvor_v_4/app/main.py` resolves it at startup (`NIRVOR_ML_ROOT` → `./src/ml` → `../Nirvor_forge/src/ml`) and inserts it on `sys.path`. No copy-paste; vendoring later means dropping the folder into `Nirvor_v_4/src/ml` — nothing else changes.
2. **Framework-agnostic core.** `handle_triage_request(payload: dict) -> dict` and `PrescriptionMatcher.match()` have no FastAPI/Forge imports. FastAPI in `app/main.py` and the optional app in `triage_handler.py` are thin `Body(...) → dict` adapters. The same handler can be mounted on Flask/Express-via-spawn without touching matching logic.
3. **Structured degradation everywhere.** Missing CSVs, corrupt data, missing env vars, unreachable API — none of them 500. Every boundary returns `{ ok, entities, error?, matcher_ready, load_error }` and the panel renders `unknown` + 0% confidence instead of hanging.
4. **Zero hardcoded drug strings.** The matcher derives every brand/generic from the CSVs at load time. Only non-drug vocabularies are in code: units (`mg`, `ml`…), dosage-form abbreviations (`Tab.`→`tablet`), and OCR glyph confusions (`0↔o`, `rn↔m`). This is enforced by a test (`test_zero_hardcoded_drug_strings`).
5. **Stateless services, stateful singleton.** Both HTTP layers are stateless per request. The only long-lived state is the process-wide `PrescriptionMatcher` singleton (`get_matcher()`), which loads ~21.6k rows once (~0.4–1 s) and serves every request from memory.

---

## 4. Directory Map

```text
Hack_Forge/
├── ARCHITECTURE.md                  ← this file
│
├── Nirvor_forge/                     ← Atlassian Forge app (Node 24, arm64, 256 MB)
│   ├── manifest.yml                  module + resource + egress allow-list declaration
│   ├── package.json                  @forge/api · @forge/bridge · @forge/react · react 18
│   ├── AGENTS.md                     Forge authoring constraints (UI Kit only, no <div>, etc.)
│   └── src/
│       ├── index.js                  re-exports resolver handler (manifest `handler: index.handler`)
│       ├── frontend/
│       │   └── index.jsx             issue-panel UI (UI Kit: Stack/Text/Textfield/Button/Lozenge)
│       ├── resolvers/
│       │   └── index.js              BFF: getText (template stub) + triagePrescription proxy
│       └── ml/                       ← ML engine root (also the Python package root)
│           ├── pyproject.toml        nirvor-ml; deps: pandas, rapidfuzz, metaphone
│           ├── requirements.txt
│           ├── nirvor_v4_ml_pipeline.ipynb   exploratory notebook
│           ├── data/
│           │   ├── medicines_raw.csv         21,714 rows — Kaggle medex.com.bd scrape (CC0)
│           │   ├── medicines_clean.csv       21,595 rows × 5 cols (see §7)
│           │   ├── generic_priors.csv        1,661 generics, Laplace-smoothed log-priors
│           │   ├── PROVENANCE.md · CLEANING_REPORT.md · EDA_SUMMARY.md
│           │   └── eda_charts/               PNGs generated by scripts/eda.py
│           ├── ml_engine/
│           │   ├── prescription_matcher.py   parser + Bayesian matcher (core algorithm, §6)
│           │   ├── triage_handler.py         request/response contract + optional FastAPI app
│           │   ├── evaluate.py               15-case acceptance + synthetic OCR stress test
│           │   ├── eval_cases.json           15 labelled noisy lines (test data only)
│           │   └── evaluation_results.json   last evaluation run (15/15, ~46–49 ms/query)
│           ├── scripts/
│           │   ├── clean_data.py             raw → clean (schema filter, dedupe, impute)
│           │   ├── eda.py                    stats + charts + EDA_SUMMARY.md
│           │   └── build_priors.py           clean → generic_priors.csv
│           └── tests/
│               ├── test_prescription_matcher.py
│               └── test_path_resolution.py
│
└── Nirvor_v_4/                       ← FastAPI host for the ML engine (Python ≥3.11)
    ├── pyproject.toml                nirvor-v4; deps: fastapi, uvicorn, pandas, rapidfuzz, metaphone
    ├── requirements.txt
    ├── app/
    │   ├── __init__.py
    │   └── main.py                   path resolution + 3 routes + import-failure guard
    └── tests/
        └── test_triage_api.py        TestClient integration tests (no network)
```

Generated/vendored artifacts not part of the architecture: `node_modules/`, `.venv/`, `.pytest_cache/`, `__pycache__/`.

---

## 5. Component Responsibilities

### 5.1 Forge Frontend — `src/frontend/index.jsx`

- Single-component app (`App`) rendered with `ForgeReconciler.render` from `@forge/react`. Only UI Kit primitives are used (`Stack`, `Heading`, `Text`, `Textfield`, `Button`, `Spinner`, `SectionMessage`, `Lozenge`) — raw HTML tags like `<div>` would break the Forge reconciler.
- Local state: `prescriptionText`, `result`, `error`, `isLoading`. `runTriage` always clears the spinner in `finally`, so a failed invoke shows an error instead of an infinite "Matching medicines…".
- Calls the resolver via `@forge/bridge` `invoke('triagePrescription', { text })`. It never calls the Python API directly (browser → external fetch is neither possible nor desirable from inside Jira).
- Renders each entity as `input → Generic (Brand), strength, form [confidence%]`; `status: "unknown"` renders a muted `unknown` lozenge. A `matcher_ready === false` response surfaces a warning banner naming `NIRVOR_DATA_DIR`.

### 5.2 Forge Resolver (BFF) — `src/resolvers/index.js`

`Resolver.define` registers two functions on the `handler` exported from `src/index.js`:

| Function | Behaviour |
|---|---|
| `getText` | Template stub kept for backward compatibility; returns `"Hello, world!"`. |
| `triagePrescription` | The real bridge. Validates `NIRVOR_TRIAGE_API_URL` and payload, `POST`s `{ text, lines, top_k }` to `${URL}/api/forge/triage` via `@forge/api` `fetch`, and normalises every outcome (non-2xx, network throw, `ok: false` body) into `{ ok, error?, matcher_ready, load_error, count, entities }`. |

Contract notes:

- The panel can never hang: every code path resolves with a structured object.
- `top_k` defaults to `3` on the wire (`topK ?? 3`); the Python handler clamps it to `[1, 10]`.
- Changing the target host requires **three** coordinated edits: the Forge variable, the `permissions.external.fetch.backend` allow-list in `manifest.yml`, then `forge deploy` + `forge install --upgrade` (see §9).

### 5.3 Forge Manifest — `manifest.yml`

Declarative wiring for the whole Forge side:

- `modules.jira:issuePanel` — one panel (`nirvor-forge-hello-world-issue-panel`), `render: native`, `resource: main` → `src/frontend/index.jsx`, `resolver.function: resolver`.
- `modules.function` — `resolver` → `handler: index.handler` (i.e. `src/index.js` → `src/resolvers/index.js`).
- `resources.main.path` — `src/frontend/index.jsx`.
- `permissions.external.fetch.backend` — egress allow-list containing only `https://nirvor-v4.example.com` (placeholder; must match the deployed `Nirvor_v_4` host). No Jira/Confluence OAuth scopes are requested — the panel only calls its own resolver.
- `app.runtime` — `nodejs24.x`, `arm64`, `256 MB`. `app.id` is the registered Forge app ARI.

### 5.4 FastAPI Service — `Nirvor_v_4/app/main.py`

Thin HTTP adapter + bootstrap. On import it:

1. Resolves `ML_ROOT` (`$NIRVOR_ML_ROOT` → `<repo>/src/ml` → `../Nirvor_forge/src/ml`, probing for `ml_engine/triage_handler.py`).
2. Prepends `ML_ROOT` to `sys.path` and imports `get_matcher` / `handle_triage_request`. Any import failure is captured as `_IMPORT_ERROR` — the app still boots and reports `ready: false` rather than crash-looping.
3. Mounts three routes:

| Route | Purpose | Failure mode |
|---|---|---|
| `GET /healthz` | Liveness probe (`{ ok: true, service }`) | Always 200 |
| `GET /api/forge/health` | `{ ready, load_error, rows, ml_root }` | 200 with `ready: false` |
| `POST /api/forge/triage` | Delegates to `handle_triage_request` | 200 with `{ ok: false, error, entities: [] }` |

No request model class is used (`payload: Any = Body(...)`) so malformed bodies reach the handler's own validation and return the same structured error the test suite asserts — never an opaque 422/500.

### 5.5 Triage Handler — `ml_engine/triage_handler.py`

The transport contract, shared by both FastAPI mounts (`app/main.py` and the optional bundled app at the bottom of this file):

- **Request:** `{ "lines": ["Napa Extra 500mg", …] }` **or** `{ "text": "Rx\n1. Tab. Seclo 20mg\n…" }`, optional `"top_k"` (default 3, clamped 1–10). `lines` takes precedence if it is a list.
- **Text splitting:** split on newlines/`;`, strip list prefixes (`1.`, `2)`, `-`, `•`), drop headers (`Rx`, `Adv:`…) and lines with < 3 letters. Hard cap `MAX_LINES = 50`.
- **Response:** `{ ok, matcher_ready, load_error, count, entities[] }` where each entity is `{ input, status, brand_name, generic_name, strength, dosage_form, manufacturer, confidence, matched_on, reason, alternatives[] }`.
- **Robustness:** non-dict payload, empty lines, and missing fields all return `{ ok: false, error, entities: [] }` with HTTP 200 by design (the Forge panel keys off `ok`, not status codes).

### 5.6 Prescription Matcher — `ml_engine/prescription_matcher.py`

The core. See §6 for the scoring model. Key structural points:

- `parse_line(text) -> ParsedLine` — OCR repair + tokenisation (form abbreviations, glued `500mg`, digit↔letter swaps).
- `PrescriptionMatcher(data_dir)` — loads CSVs, builds brand/generic surface indexes, squashed + Double-Metaphone forms, per-row strength-number sets and dosage-form log-frequencies. `ready`/`load_error` expose load health; a failed load degrades every `match()` to `unknown` instead of raising.
- `match(text, top_k)` / `match_many(lines, top_k)` — retrieve → score → softmax (see §6).
- `get_matcher()` — process-wide singleton keyed by resolved data dir; the 20k-row load happens once per process.
- Graceful optional dependencies: `pandas` is the only hard requirement (its absence → `ready = False`). `rapidfuzz` falls back to `difflib`-based shims; `metaphone` falls back to `jellyfish`, then to a hand-rolled phonetic key.

### 5.7 Evaluation — `ml_engine/evaluate.py`

Offline harness, not on the request path. Runs the 15-case acceptance suite from `eval_cases.json` (target > 90% top-1; current result 15/15) plus a synthetic stress test that corrupts random clean brand names once (glyph swap, deletion, duplication, 70% truncation, transposition, case change) and measures brand/generic top-1 and top-3 accuracy. Writes `evaluation_results.json`.

---

## 6. Matching Algorithm (PrescriptionMatcher)

Each OCR line is resolved in four stages. All drug knowledge comes from the CSVs; the constants below are the only tunables.

```text
"Tab. Seclo-20" ──► parse_line ──► name="seclo", strengths=["20"], form="tablet"
                        │
        retrieve: 4 parallel channels × top-60 (rapidfuzz process.extract)
          keys (WRatio) · squashed (ratio) · squashed (partial_ratio) · phonetic (ratio)
          — repeated for each glyph-confusion variant of the name (rn↔m, cl↔d, …, ≤12)
                        │
        score each candidate key:
          sim   = 0.50·max(Levenshtein, prefix-sim) + 0.25·token-set + 0.25·metaphone-sim
          score = 20·(sim − 1)  +  0.5·log P(generic)  +  context log-lik
                  └ OCR likelihood ┘   └─ prior (§7) ─┘   └ strength/form fit ┘
          context: strength hit 0.0 / miss −1.5 · form hit 0.0 / miss −0.75 (+ tie-breaks)
                        │
        softmax over scored candidates → confidence; top-1 wins if sim ≥ 0.62
                        ▼
        { status: matched|unknown, match: {...}, alternatives: [...] }
```

Notable details:

- **Both surface forms are indexed.** Doctors write brands and generics interchangeably, so `products_by_key` maps every normalised brand *and* generic string to its product rows; `matched_on` records which form hit and `brand_name` is `null` for generic matches.
- **Variant discount (0.97):** a glyph-confusion rewrite (e.g. `Nexurn`→`Nexum`) must beat the literal reading by > 3% to win, preventing speculative rewrites from hijacking clean matches.
- **Strength/form as evidence, not filters.** A parsed `20` that exists for the candidate adds nothing; a miss costs −1.5 (OCR digit misreads are common, so it is a penalty, not a veto). `_best_product` picks the best-fitting SKU row within the winning key.
- **Threshold:** candidates below `MIN_SIMILARITY − 0.15 (0.47)` are dropped during scoring; the winner is reported as `unknown` if its similarity is under `0.62`.

Parser repairs worth knowing: `l0mg` → strength `10`; `5OO` → `500`; `Nap4` → name `napa`; `Tab.` prefix consumed as form `tablet`; combination strengths (`120 mg/5 ml`) yield both numbers.

---

## 7. Data Layer & Offline Pipeline

Flat CSVs are the database. There is no server DB, ORM, or migration system — deployment is "copy two CSVs next to the engine".

### 7.1 Artifacts

| File | Shape | Role |
|---|---|---|
| `data/medicines_raw.csv` | 21,714 × 10 | Untouched Kaggle dump (medex.com.bd scrape, CC0). Provenance + SHA-256 in `data/PROVENANCE.md`. |
| `data/medicines_clean.csv` | 21,595 × 5 | Matcher input. Columns exactly: `brand_name, generic_name, strength, dosage_form, manufacturer`. |
| `data/generic_priors.csv` | 1,661 × 5 | `generic_name, brand_count, raw_frequency, prior_prob, log_prior`. |
| `data/eda_charts/*.png`, `EDA_SUMMARY.md`, `CLEANING_REPORT.md` | — | Generated reports; safe to regenerate, never read at runtime. |

### 7.2 Build pipeline (run offline, in order)

```text
medicines_raw.csv
  └─ scripts/clean_data.py ──► medicines_clean.csv + CLEANING_REPORT.md
       schema-whitelist to 5 cols · HTML/unicode cleanup · title-case brands ·
       dedupe on (brand, generic, strength, form) · impute missing strength/form/mfr as "unknown"
  └─ scripts/eda.py ──► EDA_SUMMARY.md + eda_charts/*.png   (analysis only)
  └─ scripts/build_priors.py ──► generic_priors.csv
       P(generic) = (count + 1) / (N + V)   Laplace α=1, N=21,595, V=1,661
```

### 7.3 Dataset facts that shape the design (from `EDA_SUMMARY.md`)

- 13,929 unique brands, 1,661 generics, 231 manufacturers, 112 dosage forms; one row = one marketed SKU (brand × strength × form).
- Heavy right skew (Gini 0.727): 450 generics (27%) have exactly one product; the top 10% of generics hold 62.4% of SKUs. Hence Laplace smoothing (no zero priors) and a *small* prior weight (`λ = 0.5`) so frequency breaks ties instead of overwhelming string similarity.
- 274 brand names (2.0%) map to multiple generics — the cases strength/form context exists to disambiguate.
- 849 strengths were imputed as `unknown` during cleaning; the matcher treats unknown strength as "no evidence", never as a mismatch against a real strength.

### 7.4 Data resolution (runtime)

Precedence for every file: explicit argument → per-file env (`NIRVOR_MEDICINES_CSV` / `NIRVOR_GENERIC_PRIORS_CSV`) → `$NIRVOR_DATA_DIR` → package-anchored `src/ml/data/`. Missing `generic_priors.csv` degrades to a flat prior; missing/corrupt `medicines_clean.csv` sets `ready = False` and all matches return `unknown` (health endpoint reports the `load_error`).

---

## 8. Request Flow (End to End)

```text
1. User pastes OCR text into the issue panel and clicks "Run triage".
2. index.jsx: invoke('triagePrescription', { text })          (@forge/bridge)
3. resolvers/index.js: reads NIRVOR_TRIAGE_API_URL (Forge variable).
   └─ unset → { ok:false, error:"NIRVOR_TRIAGE_API_URL is not set…", entities:[] } → panel shows error.
4. Resolver POSTs { text, lines, top_k:3 } to <URL>/api/forge/triage (@forge/api fetch).
   └─ host not in manifest allow-list / non-2xx / network error → structured { ok:false, … }.
5. Nirvor_v_4 app/main.py: engine import failed at boot?
   └─ yes → { ok:false, error:"ML engine unavailable (…)", matcher_ready:false, entities:[] }.
6. handle_triage_request: lines[] used directly, else text is split/cleaned; >50 lines truncated.
7. For each line: matcher.match(line, top_k)
   ├─ parse → retrieve (4 channels × variants) → Bayesian score → softmax
   └─ below threshold / data not ready → status:"unknown", confidence 0.0
8. Response { ok:true, matcher_ready, count, entities[] } travels back through the resolver
   (which re-derives count and passes matcher_ready/load_error through untouched).
9. Panel renders matched rows with confidence lozenges; matcher_ready:false adds the
   "Matcher data unavailable — check NIRVOR_DATA_DIR" warning banner.
```

Health check at any time: `GET /api/forge/health` → `{ ready, load_error, rows, ml_root }` (`rows` is 21,595 when loaded).

---

## 9. Configuration & Deployment

### 9.1 Environment variables

| Variable | Set on | Purpose |
|---|---|---|
| `NIRVOR_TRIAGE_API_URL` | Forge (`forge variables set -e development …`) | Base URL (no trailing slash) of the deployed `Nirvor_v_4`. |
| `NIRVOR_ML_ROOT` | `Nirvor_v_4` host | Absolute path to the folder containing `ml_engine/`. Default: sibling `Nirvor_forge/src/ml`. |
| `NIRVOR_DATA_DIR` | `Nirvor_v_4` host | Directory holding the two runtime CSVs. |
| `NIRVOR_MEDICINES_CSV` | `Nirvor_v_4` host | Full-path override for `medicines_clean.csv` only. |
| `NIRVOR_GENERIC_PRIORS_CSV` | `Nirvor_v_4` host | Full-path override for `generic_priors.csv` only. |

### 9.2 Deploy sequence

```powershell
# 1 — Python service (public HTTPS host; Forge cannot reach localhost)
cd Nirvor_v_4
python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
# verify: GET /api/forge/health → ready:true, rows:21595

# 2 — Forge app
cd ..\Nirvor_forge
forge variables set --environment development NIRVOR_TRIAGE_API_URL https://<your-host>
#    …and set the same host in manifest.yml permissions.external.fetch.backend…
forge deploy  --non-interactive -e development
forge install --non-interactive --upgrade --site <site> --product jira -e development
```

Changing the API host, the manifest allow-list, or any scope requires **deploy then reinstall** — code-only changes need a deploy; `forge tunnel` hot-reloads code but not manifest changes (see `AGENTS.md`).

### 9.3 Runtime characteristics

- Forge side: Node 24 on arm64, 256 MB, Atlassian-managed; cold starts are Atlassian's concern, payloads are tiny.
- Python side: single-process uvicorn by default. The matcher singleton means the CSV load (~0.4 s) and its indexes are paid once; queries run ~46–49 ms each (evaluation harness numbers). Horizontal scaling is trivially "more uvicorn processes" — each pays its own load; there is no shared state to coordinate.

---

## 10. Security Posture

- **Least privilege:** the Forge manifest requests **no** Jira/Confluence scopes. The panel only invokes its own resolver; the resolver only calls the one allow-listed host. (`AGENTS.md` additionally mandates `.asUser()` over `.asApp()` if product APIs are ever added, with explicit permission checks.)
- **Egress control:** `permissions.external.fetch.backend` is the single allow-listed origin. The placeholder `https://nirvor-v4.example.com` must be replaced before production deploy; a mismatch between this list and `NIRVOR_TRIAGE_API_URL` fails closed (structured error, no data leak).
- **No credentials in code:** the triage API is unauthenticated today, so the only secret-adjacent config is the host URL, held in Forge variables / host env — never in the repo.
- **Input handling:** the Python handler caps work at 50 lines and `top_k ≤ 10`, stringifies line items, and never echoes stack traces (`app/main.py` has a last-resort `except` that returns a typed error string). The resolver truncates upstream error bodies to 200 chars before surfacing them in Jira.
- **Data sensitivity:** prescription text transits Jira → Forge → your HTTPS host. There is no persistence of request text anywhere in the codebase (no logging of payloads beyond the template stub's `console.log(req)` in `getText` — remove that before handling real patient data).

---

## 11. Testing Strategy

Two pytest suites mirror the two Python deployables; the Forge side has lint only (`eslint src/**/*`, react-hooks rules).

| Suite | Covers |
|---|---|
| `Nirvor_v_4/tests/test_triage_api.py` | FastAPI `TestClient` end-to-end: `/healthz`, health readiness (`rows > 20,000`), matched/unknown triage of `["Napa Extra 500mg", "Monas l0mg", "zzqqxx"]`, raw-text block parsing, bad-payload structured errors (never 500), `top_k` clamping. |
| `Nirvor_forge/src/ml/tests/test_prescription_matcher.py` | Clean-CSV schema rules, priors sum to 1 with Laplace floor, `parse_line` OCR cases, the 15-case acceptance suite (> 90% gate), strength-selects-variant, confidences are ordered probabilities, gibberish → `unknown`, **zero-hardcoded-drug-strings** AST scan, corrupt/missing-data fallbacks, handler batch + text-block behaviour. |
| `Nirvor_forge/src/ml/tests/test_path_resolution.py` | `NIRVOR_DATA_DIR` / per-file env precedence, empty/missing priors degradation, empty medicines file → `unknown` not crash. |
| `ml_engine/evaluate.py` (script, not pytest) | 15-case acceptance + 1,000-sample synthetic OCR-noise stress test → `evaluation_results.json`. |

Run them with `python -m pytest -q` inside `Nirvor_v_4/` and inside `Nirvor_forge/src/ml/` respectively. Both suites require the real CSVs — they double as dataset-integrity checks.

---

## 12. Design Constraints & Trade-offs

- **Forge UI Kit only.** No `<div>`, no third-party React components, no `Table` (use `DynamicTable`). This caps how rich the panel can look but guarantees it renders inside Jira.
- **Forge cannot run Python or hold the dataset.** Hence the external service and the egress allow-list dance on every host change. A localhost URL can never work from Forge's cloud runtime.
- **Flat files over a database.** Correct at 21k rows loaded once into RAM (~49 ms/query). If the dataset grows by an order of magnitude or needs live updates, this is the first seam to replace (see §13).
- **HTTP 200 for application errors** on `/api/forge/triage` is deliberate: the Forge resolver branches on `body.ok`, and intermediaries that rewrite non-200 bodies would otherwise destroy the error message.
- **Bayesian score is hand-tuned, not learned.** `β=20`, `λ=0.5`, strength/form penalties and the 0.62 threshold are constants chosen against `eval_cases.json` + the synthetic harness. There is no training pipeline; "ML" here means probabilistic matching over empirical priors.
- **Known sharp edge:** `getText` in the resolver still `console.log`s the full invoke payload. Harmless for the stub, but it should be deleted before real prescription text flows through the panel (§10).

---

## 13. Extension Points

| Want to… | Touch | Notes |
|---|---|---|
| Add a Jira module (global page, issue action…) | `manifest.yml` + new resource | Default to `jira:globalPage` per `AGENTS.md`; resolver functions are shared. |
| Read/write Jira data from the panel | `src/frontend/index.jsx` via `@forge/bridge` `requestJira` | Preferred over resolver calls for product APIs; add minimal scopes to `manifest.yml` and reinstall. |
| Persist triage results on the issue | Resolver + Issue Properties REST API | Entity properties have no client-side API; call the REST API from the resolver (`.asUser()`). For app-owned storage use Forge KVS/SQL from the resolver only. |
| Serve the matcher from another host/framework | Mount `handle_triage_request` | It is framework-agnostic; FastAPI/Flask adapters are ~10 lines (example in its docstring). |
| Swap the dataset | Replace CSVs in `data/`, rerun `scripts/build_priors.py` | Keep the 5-column schema and re-run both pytest suites; update `PROVENANCE.md`. |
| Tune matching quality | Constants at the top of `prescription_matcher.py` | Validate with `python -m ml_engine.evaluate`; never tune against `eval_cases.json` alone — the synthetic split catches overfitting. |
| Grow the API | `Nirvor_v_4/app/main.py` | Add routes beside the three existing ones; keep the import-failure guard so a broken engine never takes liveness down. |
| Replace flat files with a DB | `PrescriptionMatcher._load` | The matcher only needs the in-memory indexes built there; everything downstream of `_load` is storage-agnostic. |

---

## 14. Hardening Notes (2026-12-17 pass)

- **ML engine:** `match()` coerces non-string input and clamps `top_k` (direct-API callers can no longer raise `AttributeError`/`IndexError`); `handle_triage_request` catches `OverflowError` on `top_k=inf`, cleans `lines[]` entries with the same prefix/header/noise rules as `text`, falls back from empty `lines` to `text`, and returns a normalized `{ok, error, matcher_ready, load_error, count, entities}` on every error path. `get_matcher()` is lock-guarded, resolves paths, and reloads if the directory *or* either per-file env override changes. Brand-vs-generic surface collisions now correctly prefer `brand`. Path precedence: directory = explicit arg > `NIRVOR_DATA_DIR` > package `data/`; the per-file env vars then override the individual file inside that directory.
- **FastAPI:** a bad `NIRVOR_ML_ROOT` now falls back to vendored/sibling instead of shadowing them; `/api/forge/health` can no longer 500; malformed JSON returns the structured contract (HTTP 200) via a `RequestValidationError` handler; the triage catch-all no longer leaks exception internals. Wheel packaging is scoped to `app*`.
- **Forge:** `getText` no longer logs requests (privacy). The resolver reads `NIRVOR_TRIAGE_API_URL` per-invoke with trim + trailing-slash stripping, validates/cleans `text`/`lines`, clamps `top_k` to [1,10], times out upstream fetches at 15 s, distinguishes invalid-JSON responses, guarantees `entities` is an array, and returns the normalized shape on all paths. The panel uses a multi-line `TextArea`, clamps confidence display to 0–100%, and never renders literal `undefined`.
- **Known approximation:** `forge lint` could not be completed in the sandbox (no Atlassian credentials / Node version warning) — run it logged-in before deploy (checklist below).

## 15. For Judges / Demo (Codegeist 2026)

**Prereqs:** Python 3.11+ with `Nirvor_v_4` deps installed; a deployed (or locally tunnelled) `Nirvor_v_4`; Forge CLI logged in (`forge login`).

**Demo script (2 minutes):**

1. Start the API: `uvicorn app.main:app --port 8000` from `Nirvor_v_4/`, open `GET /api/forge/health` → expect `{ready: true, rows: 21595}`.
2. In Jira, open any issue → **Nirvor prescription triage** panel.
3. Paste:
   ```text
   Tab. Seclo 20mg
   Napa Extra 500mg
   Monas l0mg
   zzqqxx
   ```
4. Click **Run triage**. Expect: Seclo → Omeprazole (matched, ~95%), Napa Extra → Paracetamol + Caffeine (matched), Monas `l0mg` OCR-repaired → Montelukast Sodium (matched), `zzqqxx` → `unknown` (no confident match). That last line is deliberate — it shows the system says "I don't know" instead of guessing.
5. Judge checks: bad input never crashes the panel; clearing the text disables the button; stopping the API shows a clean "Triage unavailable" error, not a spinner.

**Verification commands:**

```powershell
cd Nirvor_forge\src\ml;  python -m pytest -q     # 43 tests (matcher, handler, paths, data)
cd ..\..\Nirvor_v_4;     python -m pytest -q     # 9 tests (FastAPI contract)
cd ..\Nirvor_forge;      npm run lint            # eslint (JS/JSX only; src/ml ignored)
                         forge lint              # requires `forge login`
```

## 16. TL;DR for New Contributors

1. The **panel** (`frontend/index.jsx`) never talks to Python — it invokes the **resolver** (`resolvers/index.js`).
2. The resolver is a **validating proxy** to `POST /api/forge/triage` on the **FastAPI service** (`Nirvor_v_4/app/main.py`).
3. The service delegates to **`ml_engine`** — one shared, framework-free library that lives in `Nirvor_forge/src/ml/` and is located by path resolution, not copied.
4. The matcher is a **Bayesian fuzzy matcher** over two CSVs (21,595 SKUs, 1,661 generics); every failure mode degrades to `unknown` with a structured error, end to end.
5. Offline scripts (`clean_data → eda → build_priors`) regenerate the dataset; pytest suites in both codebases guard the contract.
