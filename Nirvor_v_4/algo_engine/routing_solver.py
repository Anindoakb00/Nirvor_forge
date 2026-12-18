"""Referral routing: weighted directed graph + Dijkstra (heapq), CPU-only.

Nodes are care levels (``primary_care``, ``district_hospital``, ...) and
specialty endpoints (``specialty:<name>``). ``compute_referral_route`` runs
Dijkstra over urgency-adjusted edge costs. ``rank_triage_queue`` orders a
triage worklist with a heap: highest severity first, then lowest OCR
confidence (most in need of human review), then highest urgency.
"""
from __future__ import annotations

import heapq
from typing import Any

_SEVERITY = {"critical": 4, "emergency": 4, "high": 3, "moderate": 2,
             "medium": 2, "low": 1, "routine": 1, "unknown": 0}
_URGENCY = {"critical": 4, "emergency": 4, "urgent": 3, "high": 3,
            "moderate": 2, "medium": 2, "routine": 1, "low": 1, "unknown": 0}
_SPECIALTIES = ("cardiology", "endocrinology", "pulmonology", "nephrology",
                "gastroenterology", "neurology", "orthopedics", "pediatrics",
                "psychiatry", "general medicine")


def _normalize_node(name: Any) -> str:
    if not isinstance(name, str):
        return ""
    return "_".join(name.strip().lower().replace("-", " ").split())


class ReferralRouter:
    """Weighted directed graph solved with a heapq priority queue."""

    def __init__(self) -> None:
        self.adjacency: dict[str, list[dict[str, Any]]] = {}

    def add_edge(self, source: str, target: str, cost: float, label: str = "") -> None:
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
            self.adjacency[src].append({"target": dst, "cost": weight, "label": label})

    @staticmethod
    def _effective_cost(edge: dict[str, Any], urgency_key: str) -> float:
        cost = float(edge["cost"])
        target = edge["target"]
        if urgency_key in ("critical", "emergency", "urgent", "high"):
            if target == "emergency":
                return cost * 0.5  # prefer the fast lane when urgent
            if edge.get("label") == "elective":
                return cost * 2.0
        elif target == "emergency":
            return cost * 1.5  # routine cases should not flood emergency
        return cost

    def compute_referral_route(self, start_node: str, target_specialty: str,
                               urgency: str = "routine") -> dict[str, Any]:
        """Dijkstra shortest/safest path to ``specialty:<target_specialty>``."""
        start = _normalize_node(start_node)
        specialty = _normalize_node(target_specialty)
        target = specialty if specialty.startswith("specialty:") or specialty in self.adjacency \
            else f"specialty:{specialty}"
        empty = {"ok": True, "found": False, "path": [], "total_cost": None,
                 "start": start_node, "target_specialty": target_specialty,
                 "urgency": urgency}
        if not start or not specialty or start not in self.adjacency \
                or target not in self.adjacency:
            return empty
        urgency_key = urgency.strip().lower() if isinstance(urgency, str) else "routine"
        dist: dict[str, float] = {start: 0.0}
        prev: dict[str, str | None] = {start: None}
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
                    prev[nxt] = node
                    heapq.heappush(heap, (new_cost, nxt))
        if target not in dist:
            return empty
        path, cur = [], target
        while cur is not None:
            path.append(cur)
            cur = prev.get(cur)
        path.reverse()
        return {"ok": True, "found": True, "path": path,
                "total_cost": dist[target], "start": start_node,
                "target_specialty": target_specialty, "urgency": urgency}

    def stats(self) -> dict[str, int]:
        return {"nodes": len(self.adjacency),
                "edges": sum(len(v) for v in self.adjacency.values())}


def _level(value: Any, table: dict[str, int]) -> int:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, min(4, int(value)))
    if isinstance(value, str):
        return table.get(value.strip().lower(), 0)
    return 0


def rank_triage_queue(cases: Any) -> list[dict[str, Any]]:
    """Priority order: severity desc, OCR confidence asc, urgency desc."""
    if not isinstance(cases, list):
        return []
    heap: list[tuple[Any, ...]] = []
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            continue
        severity = _level(case.get("severity", case.get("status")), _SEVERITY)
        urgency = _level(case.get("urgency"), _URGENCY)
        raw_conf = case.get("confidence", case.get("ocr_confidence"))
        try:
            confidence = float(raw_conf) if raw_conf is not None else 0.0
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        score = round(severity * 10 + urgency * 5 + (1.0 - confidence) * 5, 3)
        # min-heap: negate the descending keys so pop order is the priority order
        heapq.heappush(heap, (-severity, confidence, -urgency, index,
                              {**case, "priority_score": score}))
    ranked: list[dict[str, Any]] = []
    while heap:
        *_, case = heapq.heappop(heap)
        ranked.append({**case, "priority_rank": len(ranked) + 1})
    return ranked


def build_default_router() -> ReferralRouter:
    router = ReferralRouter()
    router.add_edge("primary_care", "district_hospital", 10, "referral")
    router.add_edge("primary_care", "emergency", 20, "emergency")
    router.add_edge("primary_care", "tertiary_hospital", 30, "referral")
    router.add_edge("district_hospital", "tertiary_hospital", 15, "referral")
    router.add_edge("district_hospital", "emergency", 12, "emergency")
    router.add_edge("emergency", "tertiary_hospital", 10, "emergency")
    router.add_edge("emergency", "district_hospital", 18, "step_down")
    router.add_edge("tertiary_hospital", "district_hospital", 20, "step_down")
    router.add_edge("tertiary_hospital", "primary_care", 25, "step_down")
    for specialty in _SPECIALTIES:
        node = f"specialty:{specialty}"
        router.add_edge("district_hospital", node, 25, "elective")
        router.add_edge("tertiary_hospital", node, 10, "referral")
        router.add_edge("emergency", node, 30, "emergency")
    return router


DEFAULT_ROUTER = build_default_router()


def compute_referral_route(start_node: str, target_specialty: str,
                           urgency: str = "routine") -> dict[str, Any]:
    return DEFAULT_ROUTER.compute_referral_route(start_node, target_specialty, urgency)
