"""Referral routing: weighted directed graph + Dijkstra (heapq), CPU-only.

Data (all CSV, nothing clinical in code):
    care_network.csv       edges ``source,target,cost,label,cost_class``
    urgency_levels.csv     urgency rank and cost multipliers per ``cost_class``
    severity_levels.csv    severity rank used by the triage queue
    icd10_specialties.csv  ICD-10 code -> specialty (+ urgency when supplied)

``compute_referral_route`` runs Dijkstra with urgency-adjusted edge costs:
each edge's ``cost_class`` (``emergency_entry`` / ``elective`` / ``standard``)
picks a multiplier from the urgency's row in ``urgency_levels.csv``.

``rank_triage_queue`` orders a worklist with a heap: severity desc, then OCR
confidence asc (most in need of human review), then urgency desc. A case's
effective severity is the higher of its own severity and its worst interaction
severity (``interaction_severity``). With ``explain=True`` each case also gets a
``reasons`` list.

Complexity:
    compute_referral_route  O((V + E) log V)
    rank_triage_queue       O(n log n)
"""
from __future__ import annotations

import heapq
from pathlib import Path
from typing import Any

from .data_loader import TableStatus, load_rank_table, load_table

_DEFAULT_URGENCY = "routine"
_SPECIALTY_PREFIX = "specialty:"


def _normalize_node(name: Any) -> str:
    if not isinstance(name, str):
        return ""
    return "_".join(name.strip().lower().replace("-", " ").split())


def _icd10_candidates(code: Any) -> list[str]:
    if not isinstance(code, str) or not code.strip():
        return []
    code = code.strip().upper()
    head = code.split(".", 1)[0]
    return [code] + ([head] if head != code else [])


class ReferralRouter:
    """Weighted directed graph solved with a heapq priority queue."""

    def __init__(self, urgency_table: dict[str, dict[str, float]] | None = None) -> None:
        self.adjacency: dict[str, list[dict[str, Any]]] = {}
        self.urgency_table = urgency_table or {}
        self.icd10_specialty: dict[str, dict[str, str]] = {}
        self.status: list[TableStatus] = []

    def add_edge(self, source: str, target: str, cost: float, label: str = "",
                 cost_class: str = "standard") -> None:
        src, dst = _normalize_node(source), _normalize_node(target)
        if not src or not dst or src == dst:
            return
        try:
            weight = float(cost)
        except (TypeError, ValueError):
            return
        if weight < 0:
            return
        self.adjacency.setdefault(src, [])
        self.adjacency.setdefault(dst, [])
        if not any(e["target"] == dst for e in self.adjacency[src]):
            self.adjacency[src].append({"target": dst, "cost": weight, "label": label,
                                        "cost_class": cost_class or "standard"})

    def _urgency_key(self, urgency: Any) -> str:
        key = urgency.strip().lower() if isinstance(urgency, str) else ""
        return key if key in self.urgency_table else _DEFAULT_URGENCY

    def _effective_cost(self, edge: dict[str, Any], urgency_key: str) -> float:
        row = self.urgency_table.get(urgency_key, {})
        multiplier = row.get(f"{edge.get('cost_class', 'standard')}_multiplier", 1.0)
        return float(edge["cost"]) * multiplier

    def specialties(self) -> list[str]:
        return sorted(n[len(_SPECIALTY_PREFIX):] for n in self.adjacency
                      if n.startswith(_SPECIALTY_PREFIX))

    def compute_referral_route(self, start_node: str, target_specialty: str,
                               urgency: str = "routine") -> dict[str, Any]:
        """Dijkstra shortest/safest path to ``specialty:<target_specialty>``."""
        start = _normalize_node(start_node)
        specialty = _normalize_node(target_specialty)
        target = specialty if specialty.startswith(_SPECIALTY_PREFIX) or specialty in self.adjacency \
            else f"{_SPECIALTY_PREFIX}{specialty}"
        empty = {"ok": True, "found": False, "path": [], "steps": [], "total_cost": None,
                 "start": start_node, "target_specialty": target_specialty,
                 "urgency": urgency}
        if not start or not specialty or start not in self.adjacency \
                or target not in self.adjacency:
            return empty
        urgency_key = self._urgency_key(urgency)
        dist: dict[str, float] = {start: 0.0}
        prev: dict[str, tuple[str, dict[str, Any]] | None] = {start: None}
        heap: list[tuple[float, str]] = [(0.0, start)]
        visited: set[str] = set()
        while heap:
            cost_so_far, node = heapq.heappop(heap)
            if node in visited:
                continue
            visited.add(node)
            if node == target:
                break
            for edge in self.adjacency.get(node, []):
                nxt = edge["target"]
                new_cost = round(cost_so_far + self._effective_cost(edge, urgency_key), 3)
                if nxt not in dist or new_cost < dist[nxt]:
                    dist[nxt] = new_cost
                    prev[nxt] = (node, edge)
                    heapq.heappush(heap, (new_cost, nxt))
        if target not in dist:
            return empty
        path, steps, cur = [], [], target
        while cur is not None:
            path.append(cur)
            link = prev.get(cur)
            if link is None:
                break
            node, edge = link
            steps.append({"from": node, "to": cur, "label": edge["label"],
                          "base_cost": edge["cost"],
                          "cost": round(self._effective_cost(edge, urgency_key), 3)})
            cur = node
        path.reverse()
        steps.reverse()
        return {"ok": True, "found": True, "path": path, "steps": steps,
                "total_cost": dist[target], "start": start_node,
                "target_specialty": target_specialty, "urgency": urgency,
                "urgency_applied": urgency_key}

    def specialty_for_icd10(self, icd10_code: Any) -> dict[str, str] | None:
        for candidate in _icd10_candidates(icd10_code):
            if candidate in self.icd10_specialty:
                return {**self.icd10_specialty[candidate], "matched_code": candidate}
        return None

    def route_for_icd10(self, icd10_code: Any, start_node: str = "primary_care",
                        urgency: str | None = None) -> dict[str, Any]:
        """Resolve the specialty (and urgency, if the CSV has one) for a code, then route."""
        info = self.specialty_for_icd10(icd10_code)
        if info is None:
            return {"ok": True, "found": False, "icd10_code": icd10_code,
                    "reason": "no specialty mapping for this code", "path": [],
                    "steps": [], "total_cost": None}
        if urgency:
            chosen, source = urgency, "request"
        elif info.get("urgency"):
            chosen, source = info["urgency"], "icd10_specialties.csv"
        else:
            chosen, source = _DEFAULT_URGENCY, "default (no urgency in data)"
        route = self.compute_referral_route(start_node, info["specialty"], chosen)
        return {**route, "icd10_code": icd10_code, "specialty": info["specialty"],
                "condition": info.get("condition", ""), "urgency_source": source}

    def stats(self) -> dict[str, int]:
        return {"nodes": len(self.adjacency),
                "edges": sum(len(v) for v in self.adjacency.values()),
                "specialties": len(self.specialties()),
                "icd10_codes": len(self.icd10_specialty)}


# -- triage queue -------------------------------------------------------------
_RANK_TABLES: dict[str, dict[str, int]] = {}


def _ranks(name: str) -> dict[str, int]:
    if name not in _RANK_TABLES:
        table, _ = load_rank_table(name)
        _RANK_TABLES[name] = {k: int(v.get("rank", 0)) for k, v in table.items()}
    return _RANK_TABLES[name]


def _level(value: Any, table: dict[str, int]) -> int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, min(4, int(value)))
    if isinstance(value, str):
        return table.get(value.strip().lower(), 0)
    return 0


def rank_triage_queue(cases: Any, explain: bool = False) -> list[dict[str, Any]]:
    """Priority order: severity desc, OCR confidence asc, urgency desc."""
    if not isinstance(cases, list):
        return []
    severity_table, urgency_table = _ranks("severity_levels"), _ranks("urgency_levels")
    heap: list[tuple[Any, ...]] = []
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            continue
        own = _level(case.get("severity", case.get("status")), severity_table)
        interaction = _level(case.get("interaction_severity"), severity_table)
        severity = max(own, interaction)
        urgency = _level(case.get("urgency"), urgency_table)
        raw_conf = case.get("confidence", case.get("ocr_confidence"))
        try:
            confidence = float(raw_conf) if raw_conf is not None else 0.0
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        score = round(severity * 10 + urgency * 5 + (1.0 - confidence) * 5, 3)
        ranked_case = {**case, "priority_score": score}
        if explain:
            reasons: list[str] = []
            if case.get("status") and case.get("status") != "matched":
                reasons.append(f"needs review: status '{case.get('status')}'")
            if interaction and interaction >= own:
                reasons.append(f"interaction severity '{case.get('interaction_severity')}'"
                               + (f" with {', '.join(case['interacts_with'])}"
                                  if case.get("interacts_with") else ""))
            elif own and not reasons:
                reasons.append(f"severity '{case.get('severity', case.get('status'))}'")
            if confidence < 0.85:
                reasons.append(f"OCR confidence {round(confidence * 100)}%")
            if urgency:
                reasons.append(f"urgency '{case.get('urgency')}'")
            ranked_case["reasons"] = reasons or ["no risk factors flagged"]
        # min-heap: negate the descending keys so pop order is the priority order
        heapq.heappush(heap, (-severity, confidence, -urgency, index, ranked_case))
    ranked: list[dict[str, Any]] = []
    while heap:
        *_, case = heapq.heappop(heap)
        ranked.append({**case, "priority_rank": len(ranked) + 1})
    return ranked


def build_default_router(directory: Path | None = None) -> ReferralRouter:
    urgency, urgency_status = load_rank_table("urgency_levels", directory)
    router = ReferralRouter(urgency)
    edges, edge_status = load_table("care_network", directory)
    for row in edges:
        router.add_edge(row["source"], row["target"], row["cost"],
                        row.get("label", ""), row.get("cost_class", "standard"))
    specialties, spec_status = load_table("icd10_specialties", directory)
    for row in specialties:
        router.icd10_specialty[row["icd10_code"].upper()] = {
            "specialty": row["specialty"], "condition": row.get("condition", ""),
            "urgency": row.get("urgency", "")}
    router.status = [urgency_status, edge_status, spec_status]
    return router


DEFAULT_ROUTER = build_default_router()


def compute_referral_route(start_node: str, target_specialty: str,
                           urgency: str = "routine") -> dict[str, Any]:
    return DEFAULT_ROUTER.compute_referral_route(start_node, target_specialty, urgency)
