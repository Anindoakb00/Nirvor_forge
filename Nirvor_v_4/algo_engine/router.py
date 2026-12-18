"""FastAPI router for the DSA algo engine: /api/algo/* (never 500s).

Mirrors the /api/forge/* contract style: malformed or unexpected payloads
return a structured ``{"ok": False, ...}`` body instead of raising, and no
handler calls an external API or touches the ML engine.

Endpoints:
    GET  /api/algo/health        component stats + data report (tables, gaps)
    POST /api/algo/assess        one-call assessment over triage entities
    POST /api/algo/normalize     generic names -> ingredients / routes
    POST /api/algo/interactions  conflicts, duplicates, BFS path, ICD-10 links
    POST /api/algo/outbreak      Poisson spike signals (stateless with "history")
    POST /api/algo/route         Dijkstra referral route and/or ranked queue
    GET  /api/algo/autocomplete  trie prefix search
"""
from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Body

from .assess import assess
from .data_loader import data_report
from .interaction_graph import DEFAULT_GRAPH
from .normalizer import get_normalizer
from .outbreak_detector import DEFAULT_DETECTOR, detect_signals
from .routing_solver import DEFAULT_ROUTER, rank_triage_queue
from .trie_index import default_trie_size, get_default_trie

router = APIRouter(prefix="/api/algo", tags=["algo"])


def _bad(error: str) -> dict[str, Any]:
    return {"ok": False, "error": error}


@router.get("/health")
def algo_health() -> dict[str, Any]:
    report = data_report()
    return {"ok": True, "service": "algo_engine",
            "components": {
                "interaction_graph": DEFAULT_GRAPH.stats(),
                "outbreak_detector": DEFAULT_DETECTOR.stats(),
                "routing_solver": DEFAULT_ROUTER.stats(),
                "trie_index": {"names": default_trie_size()}},
            "data": report}


@router.post("/assess")
def algo_assess(payload: Any = Body(...)) -> dict[str, Any]:
    return assess(payload)


@router.post("/normalize")
def algo_normalize(payload: Any = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return _bad("body must be a JSON object")
    generics = payload.get("generics")
    if not isinstance(generics, list):
        return _bad("provide a 'generics' list")
    normalizer = get_normalizer()
    results = [normalizer.normalize(g).as_dict() for g in generics[:200]]
    return {"ok": True, "results": results, "count": len(results)}


@router.post("/interactions")
def algo_interactions(payload: Any = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return _bad("body must be a JSON object")
    generics = payload.get("generics", payload.get("generic_names"))
    if generics is None and isinstance(payload.get("entities"), list):
        generics = [e.get("generic_name") for e in payload["entities"]
                    if isinstance(e, dict)]
    result = DEFAULT_GRAPH.check_interactions(generics or [])
    if payload.get("source") and payload.get("target"):
        result["path"] = DEFAULT_GRAPH.find_interaction_path(
            payload["source"], payload["target"])
    if payload.get("icd10_code"):
        result["icd10_edges"] = DEFAULT_GRAPH.get_icd10_edges(payload["icd10_code"])
    return result


@router.post("/outbreak")
def algo_outbreak(payload: Any = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return _bad("body must be a JSON object")
    top_k = payload.get("top_k", 5)
    window_hours = payload.get("window_hours", 24)
    baseline_windows = payload.get("baseline_windows", 1)
    if isinstance(payload.get("history"), list):
        # Stateless: history (+ any new cases) is evaluated without server memory.
        events = list(payload["history"])
        if isinstance(payload.get("cases"), list):
            events.extend(payload["cases"])
        result = detect_signals(events, top_k=top_k, window_hours=window_hours,
                                baseline_windows=baseline_windows,
                                now=payload.get("now"))
        return {"ok": True, **result}
    recorded = 0
    cases = payload.get("cases")
    if isinstance(cases, list):
        for case in cases:
            if isinstance(case, dict) and DEFAULT_DETECTOR.record_case(
                    case.get("icd10_code", ""),
                    case.get("timestamp", time.time()),
                    case.get("region", "default")):
                recorded += 1
    elif payload.get("icd10_code"):
        if DEFAULT_DETECTOR.record_case(payload["icd10_code"],
                                         payload.get("timestamp", time.time()),
                                         payload.get("region", "default")):
            recorded = 1
    signals = DEFAULT_DETECTOR.get_top_signals(
        top_k=top_k, window_hours=window_hours, baseline_windows=baseline_windows,
        now=payload.get("now"))
    return {"ok": True, "recorded": recorded, "signals": signals,
            "count": len(signals), "mode": "in_memory"}


@router.post("/route")
def algo_route(payload: Any = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return _bad("body must be a JSON object")
    response: dict[str, Any] = {"ok": True}
    if payload.get("icd10_code"):
        response["route"] = DEFAULT_ROUTER.route_for_icd10(
            payload["icd10_code"], payload.get("start_node") or "primary_care",
            payload.get("urgency"))
    elif payload.get("start_node") or payload.get("target_specialty"):
        response["route"] = DEFAULT_ROUTER.compute_referral_route(
            payload.get("start_node", ""), payload.get("target_specialty", ""),
            payload.get("urgency", "routine"))
    if isinstance(payload.get("cases"), list):
        queue = rank_triage_queue(payload["cases"], explain=bool(payload.get("explain")))
        response["queue"] = queue
        response["queue_count"] = len(queue)
    if "route" not in response and "queue" not in response:
        return _bad("provide icd10_code, start_node/target_specialty or a cases list")
    return response


@router.get("/autocomplete")
def algo_autocomplete(prefix: str = "", limit: int = 10) -> dict[str, Any]:
    results = get_default_trie().search_prefix(prefix, limit=limit)
    return {"ok": True, "prefix": prefix, "results": results,
            "count": len(results)}
