# Nirvor_v_4

FastAPI service that exposes the Nirvor_forge ML prescription/triage pipeline
(`Nirvor_forge/src/ml/ml_engine/`) to the Atlassian Forge app.

**Canonical architecture, deployment, and judge instructions: [`../ARCHITECTURE.md`](../ARCHITECTURE.md)** — this file is only the service quickstart.

## Run

```powershell
cd <Hack_Forge>\Nirvor_v_4
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

Open the clinical dashboard at <http://localhost:8000/> (vanilla static UI in
`app/static/`, served by FastAPI at `/` with assets under `/static/` — no build
step or extra dependencies; it calls the same `/api/forge/triage`,
`/api/forge/health`, and `/healthz` endpoints).

Then:

```powershell
Invoke-RestMethod http://localhost:8000/api/forge/health
Invoke-RestMethod -Method Post http://localhost:8000/api/forge/triage `
  -ContentType 'application/json' `
  -Body '{"lines": ["Napa Extra 500mg", "Monas l0mg"]}'
```

> **Forge cannot reach localhost.** For the Jira panel to work, deploy this service on a public HTTPS host and set that host in both `NIRVOR_TRIAGE_API_URL` (Forge variable) and the `manifest.yml` egress allow-list — see `../ARCHITECTURE.md` §9.
>
> **Security note:** the triage API is unauthenticated today and intended to be reachable only as the Forge egress target. Do not expose it publicly beyond that without adding a shared-secret check at a proxy first.

Import it as a library from the same environment:

```python
from app.main import app  # FastAPI ASGI app; serve with uvicorn app.main:app
```

## Configuration

| Env var | Purpose |
| --- | --- |
| `NIRVOR_ML_ROOT` | Path to the ML root containing `ml_engine/` (default: sibling `Nirvor_forge/src/ml`; a bad override falls back to vendored/sibling) |
| `NIRVOR_DATA_DIR` | Directory holding `medicines_clean.csv` / `generic_priors.csv` |
| `NIRVOR_MEDICINES_CSV` | Full path override for `medicines_clean.csv` only |
| `NIRVOR_GENERIC_PRIORS_CSV` | Full path override for `generic_priors.csv` only |

Forge-side counterpart: `NIRVOR_TRIAGE_API_URL` on the Forge app (full 5-variable table: `../ARCHITECTURE.md` §9.1).

Missing/empty data never crashes the API: entities come back as
`status: "unknown"` with `confidence: 0.0`, and `/api/forge/health` reports
`ready: false` with the load error. Malformed JSON bodies return the same
structured `{ ok: false, error, entities: [] }` shape (HTTP 200), never a 422/500.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
