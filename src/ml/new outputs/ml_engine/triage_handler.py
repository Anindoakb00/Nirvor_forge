"""Framework-agnostic handler for POST /api/forge/triage (Step 8 contract).

Request JSON (either field):
    {"lines": ["Napa Extra 500mg", "Monas l0mg"]}          # one OCR line per item
    {"text": "Rx\\n1. Tab. Seclo 20mg\\n2. Fexo 120"}         # raw OCR block, split on newlines
    optional: "top_k": 3

Response JSON:
    {"ok": true, "matcher_ready": true, "count": 2,
     "entities": [{"input": ..., "status": "matched"|"unknown", "brand_name": ..., "generic_name": ...,
                   "strength": ..., "dosage_form": ..., "manufacturer": ..., "confidence": ...,
                   "matched_on": "brand"|"generic", "alternatives": [...]}, ...]}

If the CSVs are missing or unreadable the matcher still answers: every entity comes back as
status "unknown" with generic_name "unknown" (safe fallback, never a 500).

Wire it into the existing backend, e.g. Express → spawn, Flask:

    @app.post("/api/forge/triage")
    def triage():
        return jsonify(handle_triage_request(request.get_json(silent=True) or {}))

or run the bundled FastAPI app:  uvicorn ml_engine.triage_handler:app --port 8000

Module 2 — POST /api/forge/icd10 (handle_icd10_request)
    Request:  {"symptoms": "fever, dry cough, shortness of breath", "top_k": 3}   ("text" is an alias)
    Response: {"ok": true, "matcher_ready": true, "status": "matched"|"unknown", "count": 3,
               "codes": [{"icd10_code": ..., "description": ..., "specialty": ..., "confidence": ...,
                          "similarity": ..., "matched_terms": [...], "status": "matched"}, ...]}
    Missing data, empty or gibberish text -> one code entry "unknown" (never a 500).
"""
from __future__ import annotations

import re
from typing import Any

from ml_engine.icd10_matcher import get_icd10_matcher
from ml_engine.prescription_matcher import get_matcher

MAX_LINES = 50
_LIST_PREFIX = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|[-*•])\s+")     # "1. ", "2) ", "- ", "• "
_HEADER = re.compile(r"^\s*(?:rx|r/x|adv|advice|dx)\s*[:.]?\s*$", re.I)


def _split_text(text: str) -> list[str]:
    lines = []
    for raw in re.split(r"[\r\n;]+", text):
        line = _LIST_PREFIX.sub("", raw).strip()
        if not line or _HEADER.match(line) or len(re.sub(r"[^A-Za-z]", "", line)) < 3:
            continue
        lines.append(line)
    return lines


def _entity(line: str, result: dict[str, Any]) -> dict[str, Any]:
    m = result["match"]
    return {
        "input": line,
        "status": result["status"],
        "brand_name": m.get("brand_name"),
        "generic_name": m["generic_name"],
        "strength": m["strength"],
        "dosage_form": m["dosage_form"],
        "manufacturer": m["manufacturer"],
        "confidence": m["confidence"],
        "matched_on": m.get("matched_on"),
        "reason": result.get("reason"),
        "alternatives": [
            {k: a.get(k) for k in ("brand_name", "generic_name", "strength", "dosage_form", "confidence")}
            for a in result.get("alternatives", [])
        ],
    }


def handle_triage_request(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "error": "body must be a JSON object", "entities": []}
    if isinstance(payload.get("lines"), list):
        lines = [str(x) for x in payload["lines"] if str(x).strip()]
    elif isinstance(payload.get("text"), str):
        lines = _split_text(payload["text"])
    else:
        return {"ok": False, "error": "provide 'lines' (list of strings) or 'text' (string)", "entities": []}
    try:
        top_k = max(1, min(int(payload.get("top_k", 3)), 10))
    except (TypeError, ValueError):
        top_k = 3
    lines = lines[:MAX_LINES]

    matcher = get_matcher()
    entities = [_entity(line, matcher.match(line, top_k=top_k)) for line in lines]
    return {"ok": True, "matcher_ready": matcher.ready, "load_error": matcher.load_error,
            "count": len(entities), "entities": entities}


def handle_icd10_request(payload: dict[str, Any]) -> dict[str, Any]:
    """Symptoms / triage note -> ranked ICD-10 codes (Module 2)."""
    if not isinstance(payload, dict):
        return {"ok": False, "error": "body must be a JSON object", "count": 0, "codes": []}
    text = payload.get("symptoms", payload.get("text"))
    if isinstance(text, list):                       # tolerate ["fever", "cough"]
        text = ", ".join(str(t) for t in text)
    if text is not None and not isinstance(text, str):
        return {"ok": False, "error": "'symptoms' must be a string", "count": 0, "codes": []}
    try:
        top_k = max(1, min(int(payload.get("top_k", 3)), 10))
    except (TypeError, ValueError):
        top_k = 3

    matcher = get_icd10_matcher()
    result = matcher.match(text or "", top_k=top_k)
    status = result["status"]
    if status == "matched":
        ranked = [result["match"]] + result["alternatives"]
    else:
        ranked = [result["match"]]
    codes = [{"icd10_code": c["icd10_code"], "description": c["description"], "specialty": c["specialty"],
              "confidence": c["confidence"], "similarity": c["similarity"],
              "matched_terms": c.get("matched_terms", []), "status": status} for c in ranked[:top_k]]
    return {"ok": True, "matcher_ready": matcher.ready, "load_error": matcher.load_error,
            "status": status, "reason": result.get("reason"), "count": len(codes), "codes": codes}


# ---------------------------------------------------------------- optional FastAPI app
try:  # pragma: no cover - only when fastapi is installed
    from fastapi import Body, FastAPI

    app = FastAPI(title="Nirvor_v_4 ML triage (prescriptions + ICD-10)")

    @app.post("/api/forge/triage")
    def triage(payload: dict = Body(...)) -> dict:
        return handle_triage_request(payload)

    @app.post("/api/forge/icd10")
    def icd10(payload: dict = Body(...)) -> dict:
        return handle_icd10_request(payload)

    @app.get("/api/forge/health")
    def health() -> dict:
        m, i = get_matcher(), get_icd10_matcher()
        return {"ready": m.ready, "load_error": m.load_error, "rows": len(m.meds) if m.ready else 0,
                "icd10_ready": i.ready, "icd10_load_error": i.load_error,
                "icd10_codes": len(i.codes) if i.ready else 0}
except ImportError:  # FastAPI not installed: the plain handler above still works
    app = None
