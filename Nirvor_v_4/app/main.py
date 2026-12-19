"""Nirvor_v_4 — FastAPI service exposing the Nirvor_forge ML triage pipeline.

Endpoints:
    POST /api/forge/triage   {"lines": [...]} or {"text": "...", "top_k": 3}
    GET  /api/forge/health   matcher readiness, load error and row count
    GET  /api/algo/health    DSA engine component stats (algo_engine/)
    POST /api/algo/*         interactions / outbreak / route (algo_engine/)
    GET  /healthz            plain liveness probe

The ML engine stays in Nirvor_forge/src/ml (single source of truth). Its location
is resolved, in order, from:
    1. $NIRVOR_ML_ROOT
    2. <this repo>/src/ml            (if the engine is ever vendored here)
    3. ../Nirvor_forge/src/ml        (the sibling checkout — the default layout)

Run from the Nirvor_v_4 directory:
    uv run uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _resolve_ml_root() -> Path:
    candidates = [
        _PROJECT_ROOT / "src" / "ml",
        _PROJECT_ROOT.parent / "Nirvor_forge" / "src" / "ml",
    ]
    override = os.environ.get("NIRVOR_ML_ROOT", "").strip()
    if override:
        candidate = Path(override).expanduser().resolve()
        if (candidate / "ml_engine" / "triage_handler.py").exists():
            return candidate
        # Bad/stale override must not shadow a working vendored/sibling engine.
    for candidate in candidates:
        if (candidate / "ml_engine" / "triage_handler.py").exists():
            return candidate
    return candidates[-1]


ML_ROOT = _resolve_ml_root()
if ML_ROOT.exists():
    _ml_root_str = str(ML_ROOT)
    if os.path.normcase(_ml_root_str) not in [os.path.normcase(p) for p in sys.path]:
        sys.path.insert(0, _ml_root_str)

try:
    from ml_engine.prescription_matcher import get_matcher
    from ml_engine.triage_handler import handle_triage_request

    _IMPORT_ERROR: str | None = None
except Exception as exc:  # missing engine/deps must not stop the API from booting
    get_matcher = None  # type: ignore[assignment]
    handle_triage_request = None  # type: ignore[assignment]
    _IMPORT_ERROR = f"{type(exc).__name__}: {exc}"

try:
    from ml_engine.icd10_matcher import get_icd10_matcher
    from ml_engine.triage_handler import handle_icd10_request

    _ICD10_IMPORT_ERROR: str | None = None
except Exception as exc:  # Module 2 is optional: triage must boot without sklearn
    get_icd10_matcher = None  # type: ignore[assignment]
    handle_icd10_request = None  # type: ignore[assignment]
    _ICD10_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"

from fastapi import Body, FastAPI  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

# algo_engine lives at the project root; make it importable on Vercel too.
_project_root_str = str(_PROJECT_ROOT)
if os.path.normcase(_project_root_str) not in [os.path.normcase(p) for p in sys.path]:
    sys.path.insert(0, _project_root_str)

try:
    from algo_engine.router import router as _algo_router

    _ALGO_IMPORT_ERROR: str | None = None
except Exception as exc:  # algo engine must never stop the forge API booting
    _algo_router = None  # type: ignore[assignment]
    _ALGO_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"

app = FastAPI(title="Nirvor_v_4", version="1.0.0",
              description="Prescription OCR triage backed by the Nirvor_forge ML engine.")

if _algo_router is not None:
    app.include_router(_algo_router)

_STATIC_DIR = Path(__file__).resolve().parent / "static"


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    """Clinical triage dashboard (vanilla static UI, same-origin API calls)."""
    return FileResponse(_STATIC_DIR / "index.html")


@app.exception_handler(RequestValidationError)
def _validation_handler(_req, _exc):  # noqa: ANN001, ANN202
    # Malformed/empty JSON must follow the same structured contract as bad payloads.
    return JSONResponse(status_code=200, content={
        "ok": False, "error": "body must be a JSON object",
        "matcher_ready": False, "count": 0, "entities": []})


@app.get("/healthz")
def healthz() -> dict[str, Any]:
    return {"ok": True, "service": "nirvor_v_4"}


@app.get("/api/forge/health")
def forge_health() -> dict[str, Any]:
    if _IMPORT_ERROR or get_matcher is None:
        body: dict[str, Any] = {"ready": False, "load_error": _IMPORT_ERROR, "rows": 0,
                                "ml_root": str(ML_ROOT)}
    else:
        try:
            matcher = get_matcher()
        except Exception as exc:  # readiness probe must never 500
            body = {"ready": False, "load_error": f"{type(exc).__name__}: {exc}",
                    "rows": 0, "ml_root": str(ML_ROOT)}
        else:
            body = {"ready": matcher.ready, "load_error": matcher.load_error,
                    "rows": len(matcher.meds) if matcher.ready else 0, "ml_root": str(ML_ROOT)}
    if _ICD10_IMPORT_ERROR or get_icd10_matcher is None:
        body.update({"icd10_ready": False, "icd10_load_error": _ICD10_IMPORT_ERROR,
                     "icd10_codes": 0})
    else:
        try:
            icd10 = get_icd10_matcher()
        except Exception as exc:  # readiness probe must never 500
            body.update({"icd10_ready": False,
                         "icd10_load_error": f"{type(exc).__name__}: {exc}",
                         "icd10_codes": 0})
        else:
            body.update({"icd10_ready": icd10.ready, "icd10_load_error": icd10.load_error,
                         "icd10_codes": len(icd10.codes) if icd10.ready else 0})
    return body


@app.post("/api/forge/triage")
def forge_triage(payload: Any = Body(...)) -> dict[str, Any]:
    """Match OCR prescription lines to medicines. Never 500s on bad input or missing data."""
    if _IMPORT_ERROR or handle_triage_request is None:
        return {"ok": False, "error": f"ML engine unavailable ({_IMPORT_ERROR})",
                "matcher_ready": False, "count": 0, "entities": []}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "body must be a JSON object",
                "matcher_ready": False, "count": 0, "entities": []}
    try:
        return handle_triage_request(payload)
    except Exception:  # last-resort guard: structured fallback, never leak internals
        try:
            ready = bool(get_matcher and get_matcher().ready)
        except Exception:
            ready = False
        return {"ok": False, "error": "triage failed",
                "matcher_ready": ready, "count": 0, "entities": []}


@app.post("/api/forge/icd10")
def forge_icd10(payload: Any = Body(...)) -> dict[str, Any]:
    """Match symptom text to ICD-10 codes. Optional-degrade when Module 2 is unavailable."""
    if _ICD10_IMPORT_ERROR or handle_icd10_request is None:
        return {"ok": False, "error": f"ICD-10 engine unavailable ({_ICD10_IMPORT_ERROR})",
                "matcher_ready": False, "load_error": _ICD10_IMPORT_ERROR,
                "status": "unknown", "count": 0, "codes": []}
    if not isinstance(payload, dict):
        return {"ok": False, "error": "body must be a JSON object",
                "matcher_ready": False, "load_error": None,
                "status": "unknown", "count": 0, "codes": []}
    try:
        return handle_icd10_request(payload)
    except Exception:  # last-resort guard: structured fallback, never leak internals
        try:
            ready = bool(get_icd10_matcher and get_icd10_matcher().ready)
        except Exception:
            ready = False
        return {"ok": False, "error": "icd10 matching failed",
                "matcher_ready": ready, "load_error": None,
                "status": "unknown", "count": 0, "codes": []}


# Mounted last so it never shadows /healthz or /api/* routes above.
if _STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")
