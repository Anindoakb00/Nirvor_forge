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
"""
from __future__ import annotations

import re
from typing import Any

try:  # works as ml_engine.triage_handler, as a top-level module, and as a package member
    from .prescription_matcher import get_matcher
except ImportError:  # pragma: no cover
    from ml_engine.prescription_matcher import get_matcher  # type: ignore[no-redef]

MAX_LINES = 50
_LIST_PREFIX = re.compile(r"^\s*(?:\(?\d{1,2}[.)]|[-*•])\s*")     # "1. ", "1.", "2) ", "- ", "• "
_HEADER = re.compile(r"^\s*(?:rx|r/x|adv|advice|dx)\s*[:.]?\s*$", re.I)
_HEADER_PREFIX = re.compile(r"^\s*(?:rx|r/x|adv|advice|dx)\s*[:.]\s*", re.I)


def _clean_line(raw: str) -> str | None:
    """Strip list prefixes/headers/noise from one line; None means 'drop this line'."""
    line = _LIST_PREFIX.sub("", str(raw)).strip()
    line = _HEADER_PREFIX.sub("", line).strip()
    line = _LIST_PREFIX.sub("", line).strip()
    if not line or _HEADER.match(line) or len(re.sub(r"[^A-Za-z]", "", line)) < 3:
        return None
    return line


def _split_text(text: str) -> list[str]:
    lines = []
    for raw in re.split(r"[\r\n;]+", text):
        cleaned = _clean_line(raw)
        if cleaned is not None:
            lines.append(cleaned)
    return lines


def _entity(line: str, result: dict[str, Any]) -> dict[str, Any]:
    m = result.get("match") or {}
    return {
        "input": line,
        "status": result.get("status", "unknown"),
        "brand_name": m.get("brand_name"),
        "generic_name": m.get("generic_name", "unknown"),
        "strength": m.get("strength", "unknown"),
        "dosage_form": m.get("dosage_form", "unknown"),
        "manufacturer": m.get("manufacturer", "unknown"),
        "confidence": m.get("confidence", 0.0),
        "matched_on": m.get("matched_on"),
        "reason": result.get("reason"),
        "alternatives": [
            {k: a.get(k) for k in ("brand_name", "generic_name", "strength", "dosage_form", "confidence")}
            for a in result.get("alternatives", [])
        ],
    }


def _error(error: str) -> dict[str, Any]:
    return {"ok": False, "error": error, "matcher_ready": False, "load_error": None,
            "count": 0, "entities": []}


def handle_triage_request(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return _error("body must be a JSON object")
    lines: list[str] = []
    raw_lines = payload.get("lines")
    if isinstance(raw_lines, list):
        for item in raw_lines:
            if item is None:
                continue
            cleaned = _clean_line(str(item))
            if cleaned is not None:
                lines.append(cleaned)
    if not lines and isinstance(payload.get("text"), str):
        lines = _split_text(payload["text"])
    if not lines:
        if isinstance(raw_lines, list) or isinstance(payload.get("text"), str):
            return _error("no prescription lines found in payload")
        return _error("provide 'lines' (list of strings) or 'text' (string)")
    try:
        top_k = max(1, min(int(payload.get("top_k", 3)), 10))
    except (TypeError, ValueError, OverflowError):
        top_k = 3
    lines = lines[:MAX_LINES]

    matcher = get_matcher()
    entities = [_entity(line, matcher.match(line, top_k=top_k)) for line in lines]
    return {"ok": True, "matcher_ready": matcher.ready, "load_error": matcher.load_error,
            "count": len(entities), "entities": entities}


# ---------------------------------------------------------------- optional FastAPI app
try:  # pragma: no cover - only when fastapi is installed
    from fastapi import Body, FastAPI

    app = FastAPI(title="Nirvor_v_4 ML triage")

    @app.post("/api/forge/triage")
    def triage(payload: dict = Body(...)) -> dict:
        return handle_triage_request(payload)

    @app.get("/api/forge/health")
    def health() -> dict:
        m = get_matcher()
        return {"ready": m.ready, "load_error": m.load_error, "rows": len(m.meds) if m.ready else 0}
except ImportError:  # FastAPI not installed: the plain handler above still works
    app = None
