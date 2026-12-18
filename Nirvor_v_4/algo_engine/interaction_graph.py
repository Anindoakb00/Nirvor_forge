"""Drug-interaction graph: adjacency list + BFS, CPU-only, no external APIs.

Nodes are canonical ingredient keys produced by ``IngredientNormalizer``. The
matcher's ``"Warfarin Sodium"`` and a CSV's ``"Warfarin"`` reach the same node,
and ``"Clopidogrel + Aspirin"`` reaches two nodes. Edges are undirected and
stored in both directions.

Every edge comes from ``data/interaction_edges.csv`` and every ICD-10 link from
``data/icd10_links.csv``, each tagged with its ``dataset`` (e.g. ``fixture_demo``)
and ``source``. This module holds no clinical facts. Unknown or empty input
never raises.

Complexity, for n input generics with I ingredients in total:
    check_interactions     O(I + sum of degrees of the present nodes), i.e. O(V + E) worst case
    find_interaction_path  O(V + E) BFS
    get_icd10_edges        O(1) hash lookups (exact code, then the code before the dot)
"""
from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any

from .data_loader import TableStatus, load_rank_table, load_table
from .normalizer import IngredientNormalizer, get_normalizer


def normalize_generic(name: Any) -> str:
    """Whitespace/case normalisation only (kept for backward compatibility)."""
    if not isinstance(name, str):
        return ""
    return " ".join(name.strip().lower().replace("_", " ").split())


def _icd10_candidates(code: str) -> list[str]:
    """Exact code first, then the code before the dot (``E11.9`` -> ``E11``)."""
    code = code.strip().upper()
    if not code:
        return []
    out = [code]
    head = code.split(".", 1)[0]
    if head and head != code:
        out.append(head)
    return out


class InteractionGraph:
    """Adjacency-list interaction graph: ``dict[str, list[dict]]``."""

    def __init__(self, normalizer: IngredientNormalizer | None = None,
                 severity_ranks: dict[str, int] | None = None) -> None:
        self.normalizer = normalizer or IngredientNormalizer()
        self.severity_ranks = severity_ranks or {}
        self.adjacency: dict[str, list[dict[str, Any]]] = {}
        self.icd10_edges: dict[str, list[dict[str, Any]]] = {}
        self._display: dict[str, str] = {}
        self.status: list[TableStatus] = []

    # -- construction -----------------------------------------------------
    def _key(self, name: Any) -> str:
        key = self.normalizer.ingredient_key(name)
        return key or normalize_generic(name)

    def _node(self, name: str) -> str:
        key = self._key(name)
        if key and key not in self.adjacency:
            self.adjacency[key] = []
            self._display[key] = " ".join(name.strip().split()) or key
        return key

    def _severity(self, severity: Any) -> str:
        label = severity.strip().lower() if isinstance(severity, str) else ""
        if self.severity_ranks:
            return label if label in self.severity_ranks else "unknown"
        return label or "unknown"

    def severity_rank(self, severity: Any) -> int:
        label = severity.strip().lower() if isinstance(severity, str) else ""
        return int(self.severity_ranks.get(label, 0))

    def add_interaction(self, drug_a: str, drug_b: str, severity: str,
                        explanation: str, dataset: str = "", source: str = "") -> None:
        a, b = self._node(drug_a), self._node(drug_b)
        if not a or not b or a == b:
            return
        sev = self._severity(severity)
        for src, dst in ((a, b), (b, a)):
            if not any(e["target"] == dst for e in self.adjacency[src]):
                self.adjacency[src].append({
                    "target": dst, "edge_type": "drug_interaction",
                    "severity": sev, "explanation": explanation,
                    "dataset": dataset or "unlabelled", "source": source})

    def add_icd10_edge(self, icd10_code: str, target: str, edge_type: str,
                       note: str = "", dataset: str = "", source: str = "") -> None:
        if not isinstance(icd10_code, str) or not icd10_code.strip():
            return
        code = icd10_code.strip().upper()
        self.icd10_edges.setdefault(code, []).append(
            {"target": target, "edge_type": edge_type, "note": note,
             "dataset": dataset or "unlabelled", "source": source})

    def has_node(self, generic: Any) -> bool:
        return self._key(generic) in self.adjacency

    def display_name(self, key: str) -> str:
        return self._display.get(key, key)

    # -- queries ----------------------------------------------------------
    def check_interactions(self, generics: Any) -> dict[str, Any]:
        """Flag conflicts and duplicate ingredients among ``generics``.

        Each generic string is normalised into ingredients first, so combination
        products and salt forms are covered. Returns:
            conflicts   interaction edges between ingredients of the inputs
            duplicates  ingredients that appear in two or more different inputs
            ingredients per-input normalisation (ingredients, routes)
            unknown     inputs with no ingredient in the graph
        """
        if not isinstance(generics, (list, tuple)):
            generics = [generics] if generics else []
        inputs: list[str] = []
        seen_inputs: set[str] = set()
        for item in generics:
            if not isinstance(item, str):
                continue
            text = " ".join(item.split())
            if text and text.lower() not in seen_inputs:
                seen_inputs.add(text.lower())
                inputs.append(text)

        owners: dict[str, list[str]] = {}  # ingredient -> inputs containing it
        normalised: list[dict[str, Any]] = []
        unknown: list[str] = []
        for text in inputs:
            norm = self.normalizer.normalize(text)
            keys = norm.ingredients or [normalize_generic(text)]
            normalised.append({**norm.as_dict(), "ingredients": keys,
                               "in_graph": [k for k in keys if k in self.adjacency]})
            for key in keys:
                owners.setdefault(key, [])
                if text not in owners[key]:
                    owners[key].append(text)
            if not any(k in self.adjacency for k in keys):
                unknown.append(text)

        present = [k for k in owners if k in self.adjacency]
        order = {k: i for i, k in enumerate(present)}
        conflicts: list[dict[str, Any]] = []
        for a in present:
            for edge in self.adjacency[a]:
                b = edge["target"]
                if b not in order or order[b] <= order[a]:
                    continue
                inputs_a, inputs_b = owners[a], owners[b]
                same_product = (len(inputs_a) == 1 and inputs_a == inputs_b)
                conflicts.append({
                    "drug_a": self.display_name(a),
                    "drug_b": self.display_name(b),
                    "severity": edge["severity"],
                    "severity_rank": self.severity_rank(edge["severity"]),
                    "explanation": edge["explanation"],
                    "inputs_a": inputs_a, "inputs_b": inputs_b,
                    "same_product": same_product,
                    "path": [self.display_name(a), self.display_name(b)],
                    "dataset": edge["dataset"], "source": edge["source"]})
        conflicts.sort(key=lambda c: (-c["severity_rank"], c["drug_a"], c["drug_b"]))

        duplicates = [
            {"ingredient": self.display_name(k) if k in self.adjacency else k,
             "inputs": owners[k]}
            for k in owners if len(owners[k]) > 1]

        return {"ok": True, "conflicts": conflicts, "count": len(conflicts),
                "checked": len(present), "unknown": unknown,
                "duplicates": duplicates, "ingredients": normalised}

    def find_interaction_path(self, source: Any, target: Any) -> dict[str, Any]:
        """BFS shortest path between two generics; unknown nodes are safe."""
        src, dst = self._key(source), self._key(target)
        empty = {"ok": True, "found": False, "path": [], "hops": 0, "edges": []}
        if not src or not dst or src not in self.adjacency or dst not in self.adjacency:
            return empty
        if src == dst:
            return {"ok": True, "found": True,
                    "path": [self.display_name(src)], "hops": 0, "edges": []}
        queue: deque[str] = deque([src])
        parent: dict[str, tuple[str, dict[str, Any]] | None] = {src: None}
        while queue and dst not in parent:
            node = queue.popleft()
            for edge in self.adjacency.get(node, []):
                nxt = edge["target"]
                if nxt in parent:
                    continue
                parent[nxt] = (node, edge)
                if nxt == dst:
                    break
                queue.append(nxt)
        if dst not in parent:
            return empty
        path_keys, edges, cur = [], [], dst
        while cur != src:
            prev, edge = parent[cur]  # type: ignore[misc]
            path_keys.append(cur)
            edges.append({"from": self.display_name(prev),
                          "to": self.display_name(cur),
                          "severity": edge["severity"],
                          "explanation": edge["explanation"],
                          "dataset": edge["dataset"]})
            cur = prev
        path_keys.append(src)
        path_keys.reverse()
        edges.reverse()
        return {"ok": True, "found": True,
                "path": [self.display_name(k) for k in path_keys],
                "hops": len(edges), "edges": edges}

    def get_icd10_edges(self, icd10_code: Any) -> list[dict[str, Any]]:
        """Links for a code: exact match first, else the code before the dot."""
        if not isinstance(icd10_code, str):
            return []
        for candidate in _icd10_candidates(icd10_code):
            if candidate in self.icd10_edges:
                return [{**e, "matched_code": candidate}
                        for e in self.icd10_edges[candidate]]
        return []

    def stats(self) -> dict[str, Any]:
        edges = sum(len(v) for v in self.adjacency.values()) // 2
        datasets: dict[str, int] = {}
        for node, items in self.adjacency.items():
            for e in items:
                if node < e["target"]:
                    datasets[e["dataset"]] = datasets.get(e["dataset"], 0) + 1
        return {"nodes": len(self.adjacency), "edges": edges,
                "icd10_codes": len(self.icd10_edges), "edge_datasets": datasets}


def build_default_graph(directory: Path | None = None) -> InteractionGraph:
    """Graph from ``interaction_edges.csv`` + ``icd10_links.csv`` (never raises)."""
    normalizer = (IngredientNormalizer.from_csv(directory) if directory
                  else get_normalizer())
    ranks, rank_status = load_rank_table("severity_levels", directory)
    graph = InteractionGraph(normalizer, {k: int(v.get("rank", 0)) for k, v in ranks.items()})
    edges, edge_status = load_table("interaction_edges", directory)
    for row in edges:
        graph.add_interaction(row["drug_a"], row["drug_b"], row["severity"],
                              row["explanation"], row.get("dataset", ""),
                              row.get("source", ""))
    links, link_status = load_table("icd10_links", directory)
    for row in links:
        graph.add_icd10_edge(row["icd10_code"], row["target"], row["edge_type"],
                             row.get("note", ""), row.get("dataset", ""),
                             row.get("source", ""))
    graph.status = [rank_status, edge_status, link_status]
    return graph


DEFAULT_GRAPH = build_default_graph()


def check_interactions(generics: list[str]) -> dict[str, Any]:
    return DEFAULT_GRAPH.check_interactions(generics)


def find_interaction_path(source: str, target: str) -> dict[str, Any]:
    return DEFAULT_GRAPH.find_interaction_path(source, target)
