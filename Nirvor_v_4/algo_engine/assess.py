"""One-call clinical assessment over triage output (``POST /api/algo/assess``).

Pipeline (each step is one of the engine's data structures):
    1. Verification gate: only ``status == "matched"`` entities go into the
       interaction check. The others are listed as ``skipped_unverified``,
       counted rather than silently used.
    2. Normalise + interaction graph: conflicts and duplicate ingredients
       across the verified lines.
    3. ICD-10 links (hash lookup, falling back to the code before the dot) and a
       Dijkstra referral route for each supplied code (or, when no code was
       supplied, an optional symptom-text prediction via the Module 2 matcher).
    4. Heap-ordered review queue. Each line's worst interaction severity raises
       its priority, and each line gets a ``reasons`` list.
    5. Stateless Poisson outbreak signals over caller-supplied history.
    6. Data provenance: which datasets the findings came from, and the gaps.

Never raises: malformed parts of the payload are skipped and reported.
"""
from __future__ import annotations

from typing import Any

from .data_loader import data_report
from .interaction_graph import DEFAULT_GRAPH, InteractionGraph
from .outbreak_detector import detect_signals
from .routing_solver import DEFAULT_ROUTER, ReferralRouter, rank_triage_queue

_MAX_ENTITIES = 50
_MAX_CODES = 10
_MAX_HISTORY = 5000


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _is_known(value: Any) -> bool:
    text = _text(value)
    return bool(text) and text.lower() != "unknown"


def _codes(payload: dict[str, Any]) -> list[str]:
    raw = payload.get("icd10_codes")
    if isinstance(raw, str):
        raw = raw.replace(";", ",").split(",")
    found: list[str] = []
    for item in raw if isinstance(raw, list) else []:
        code = item.get("icd10_code") if isinstance(item, dict) else item
        code = _text(code).upper()
        if code and code != "UNKNOWN" and code not in found:
            found.append(code)
    return found[:_MAX_CODES]


def _predict_codes_from_symptoms(payload: dict[str, Any]) -> tuple[list[str], dict[str, Any] | None]:
    """Optional Module 2 fallback: predict codes when none were supplied.

    Returns (codes, detail). Never raises and never changes explicit codes:
    callers that pass icd10_codes keep exactly that behaviour.
    """
    for key in ("symptoms", "symptom_text", "text"):
        raw = payload.get(key)
        if isinstance(raw, list):
            raw = ", ".join(str(t) for t in raw)
        if isinstance(raw, str) and _text(raw):
            text = raw
            break
    else:
        return [], None
    try:
        from ml_engine.icd10_matcher import get_icd10_matcher
    except Exception:
        return [], None
    try:
        result = get_icd10_matcher().match(text, top_k=_MAX_CODES)
    except Exception:
        return [], None
    if result.get("status") != "matched":
        return [], {"status": result.get("status"), "reason": result.get("reason")}
    ranked = [result["match"]] + list(result.get("alternatives", []))
    codes = [c.get("icd10_code") for c in ranked
             if isinstance(c, dict) and _text(c.get("icd10_code")).upper() != "UNKNOWN"]
    detail: dict[str, Any] = {"status": "matched", "source": "icd10_matcher",
                              "codes": codes[:_MAX_CODES]}
    return codes[:_MAX_CODES], detail


def assess(payload: Any, graph: InteractionGraph | None = None,
           router: ReferralRouter | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {"ok": False, "error": "body must be a JSON object"}
    graph = graph or DEFAULT_GRAPH
    router = router or DEFAULT_ROUTER

    raw_entities = payload.get("entities")
    entities = [e for e in raw_entities if isinstance(e, dict)][:_MAX_ENTITIES] \
        if isinstance(raw_entities, list) else []
    lines: list[dict[str, Any]] = []
    for index, entity in enumerate(entities):
        lines.append({
            "id": _text(entity.get("input")) or f"line-{index + 1}",
            "generic_name": _text(entity.get("generic_name")) or "unknown",
            "status": _text(entity.get("status")) or "unknown",
            "confidence": entity.get("confidence"),
            "verified": entity.get("status") == "matched" and _is_known(entity.get("generic_name")),
        })

    verified = [line for line in lines if line["verified"]]
    skipped = [{"id": line["id"], "status": line["status"]}
               for line in lines if not line["verified"]]
    interactions = graph.check_interactions([line["generic_name"] for line in verified])

    # worst interaction per generic -> raises that line's queue priority
    worst: dict[str, tuple[int, str, list[str]]] = {}
    for conflict in interactions["conflicts"]:
        if conflict.get("same_product"):
            continue
        for mine, other in (("inputs_a", "drug_b"), ("inputs_b", "drug_a")):
            for generic in conflict[mine]:
                rank = conflict["severity_rank"]
                prev = worst.get(generic.lower())
                partners = (prev[2] if prev else []) + [conflict[other]]
                if prev is None or rank > prev[0]:
                    worst[generic.lower()] = (rank, conflict["severity"], partners)
                else:
                    worst[generic.lower()] = (prev[0], prev[1], partners)

    # generic string -> prescription line ids, so findings point at lines
    line_ids: dict[str, list[str]] = {}
    for line in verified:
        line_ids.setdefault(line["generic_name"].lower(), []).append(line["id"])

    def _ids(generics: list[str]) -> list[str]:
        return [i for g in generics for i in line_ids.get(g.lower(), [])]

    for conflict in interactions["conflicts"]:
        conflict["lines_a"] = _ids(conflict["inputs_a"])
        conflict["lines_b"] = _ids(conflict["inputs_b"])
    duplicate_of: dict[str, list[str]] = {}
    for duplicate in interactions["duplicates"]:
        duplicate["lines"] = _ids(duplicate["inputs"])
        for line_id in duplicate["lines"]:
            duplicate_of.setdefault(line_id, []).append(duplicate["ingredient"])

    urgency = _text(payload.get("urgency")) or None
    cases = []
    for line in lines:
        case = {"id": line["id"], "generic_name": line["generic_name"],
                "status": line["status"], "confidence": line["confidence"]}
        if not line["verified"]:
            case["severity"] = "high"  # unverified lines go to the top for human review
        if urgency:
            case["urgency"] = urgency
        hit = worst.get(line["generic_name"].lower()) if line["verified"] else None
        if hit:
            case["interaction_severity"] = hit[1]
            case["interacts_with"] = sorted(set(hit[2]))
        cases.append(case)
    queue = rank_triage_queue(cases, explain=True)
    for item in queue:
        shared = duplicate_of.get(item["id"])
        if shared:
            item["duplicate_ingredients"] = shared
            reasons = [r for r in item["reasons"] if r != "no risk factors flagged"]
            item["reasons"] = reasons + [
                f"same ingredient on another line: {', '.join(shared)}"]

    start = _text(payload.get("start_node")) or "primary_care"
    supplied = _codes(payload)
    predicted_detail: dict[str, Any] | None = None
    codes = supplied
    if not codes:
        codes, predicted_detail = _predict_codes_from_symptoms(payload)
    conditions = []
    for code in codes:
        conditions.append({
            "icd10_code": code,
            "links": graph.get_icd10_edges(code),
            "referral": router.route_for_icd10(code, start, urgency),
        })

    history = payload.get("history")
    outbreak = None
    if isinstance(history, list):
        try:
            window_hours = float(payload.get("window_hours", 24))
        except (TypeError, ValueError):
            window_hours = 24.0
        try:
            baseline_windows = int(payload.get("baseline_windows", 3))
        except (TypeError, ValueError):
            baseline_windows = 3
        outbreak = detect_signals(history[-_MAX_HISTORY:], top_k=payload.get("top_k", 5),
                                  window_hours=window_hours,
                                  baseline_windows=baseline_windows,
                                  now=payload.get("now"))

    datasets = sorted({c["dataset"] for c in interactions["conflicts"]}
                      | {link["dataset"] for cond in conditions for link in cond["links"]})
    report = data_report()
    return {
        "ok": True,
        "verified_count": len(verified),
        "skipped_unverified": skipped,
        "interactions": interactions,
        "duplicates": interactions["duplicates"],
        "conditions": conditions,
        "icd10_predicted": predicted_detail,
        "queue": queue,
        "outbreak": outbreak,
        "provenance": {
            "finding_datasets": datasets,
            "contains_fixture_data": "fixture_demo" in datasets,
            "notice": "fixture_demo rows are placeholder data, not clinically sourced; "
                      "do not use them for clinical decisions.",
        },
        "data_gaps": report["gaps"],
    }
