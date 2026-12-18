"""Drug-interaction graph: adjacency list + BFS, CPU-only, no external APIs.

Nodes are standardized generic names (see ``normalize_generic``). Edges are
undirected drug-interaction facts stored in both directions, plus optional
``icd10_code -> specialty/precaution`` edges kept in a separate map so drug
BFS never mixes node types. Unknown or empty input never raises.
"""
from __future__ import annotations

from collections import deque
from typing import Any

_SEVERITY_RANK = {"high": 3, "moderate": 2, "low": 1}


def normalize_generic(name: Any) -> str:
    """Standardize a generic name for node lookup; non-strings become ''."""
    if not isinstance(name, str):
        return ""
    return " ".join(name.strip().lower().replace("_", " ").split())


class InteractionGraph:
    """Adjacency-list interaction graph: ``dict[str, list[dict]]``."""

    def __init__(self) -> None:
        self.adjacency: dict[str, list[dict[str, Any]]] = {}
        self.icd10_edges: dict[str, list[dict[str, Any]]] = {}
        self._display: dict[str, str] = {}

    # -- construction -----------------------------------------------------
    def _node(self, name: str) -> str:
        key = normalize_generic(name)
        if key and key not in self.adjacency:
            self.adjacency[key] = []
            self._display[key] = " ".join(name.strip().split()) or key
        return key

    def add_interaction(self, drug_a: str, drug_b: str, severity: str,
                        explanation: str) -> None:
        a, b = self._node(drug_a), self._node(drug_b)
        if not a or not b or a == b:
            return
        sev = severity.lower() if severity.lower() in _SEVERITY_RANK else "low"
        for src, dst in ((a, b), (b, a)):
            if not any(e["target"] == dst for e in self.adjacency[src]):
                self.adjacency[src].append({
                    "target": dst, "edge_type": "drug_interaction",
                    "severity": sev, "explanation": explanation})

    def add_icd10_edge(self, icd10_code: str, target: str, edge_type: str,
                       note: str = "") -> None:
        if not isinstance(icd10_code, str) or not icd10_code.strip():
            return
        code = icd10_code.strip().upper()
        self.icd10_edges.setdefault(code, []).append(
            {"target": target, "edge_type": edge_type, "note": note})

    def has_node(self, generic: Any) -> bool:
        return normalize_generic(generic) in self.adjacency

    def display_name(self, key: str) -> str:
        return self._display.get(key, key)

    # -- queries ----------------------------------------------------------
    def check_interactions(self, generics: Any) -> dict[str, Any]:
        """Flag conflicts among ``generics``; unknown/empty input is safe."""
        if not isinstance(generics, (list, tuple)):
            generics = [generics] if generics else []
        keys: list[str] = []
        unknown: list[str] = []
        for item in generics:
            key = normalize_generic(item)
            if not key:
                continue
            if key not in self.adjacency:
                unknown.append(item if isinstance(item, str) else str(item))
            elif key not in keys:
                keys.append(key)
        conflicts: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for i, a in enumerate(keys):
            for edge in self.adjacency.get(a, []):
                b = edge["target"]
                if b not in keys or keys.index(b) <= i:
                    continue
                pair = tuple(sorted((a, b)))
                if pair in seen:
                    continue
                seen.add(pair)
                conflicts.append({
                    "drug_a": self.display_name(a),
                    "drug_b": self.display_name(b),
                    "severity": edge["severity"],
                    "explanation": edge["explanation"]})
        conflicts.sort(key=lambda c: -_SEVERITY_RANK.get(c["severity"], 0))
        return {"ok": True, "conflicts": conflicts, "count": len(conflicts),
                "checked": len(keys), "unknown": unknown}

    def find_interaction_path(self, source: Any, target: Any) -> dict[str, Any]:
        """BFS shortest path between two generics; unknown nodes are safe."""
        src, dst = normalize_generic(source), normalize_generic(target)
        empty = {"ok": True, "found": False, "path": [], "hops": 0, "edges": []}
        if not src or not dst or src not in self.adjacency or dst not in self.adjacency:
            return empty
        if src == dst:
            return {"ok": True, "found": True,
                    "path": [self.display_name(src)], "hops": 0, "edges": []}
        queue: deque[str] = deque([src])
        parent: dict[str, tuple[str, dict[str, Any]] | None] = {src: None}
        while queue:
            node = queue.popleft()
            for edge in self.adjacency.get(node, []):
                nxt = edge["target"]
                if nxt in parent:
                    continue
                parent[nxt] = (node, edge)
                if nxt == dst:
                    queue.clear()
                    break
                queue.append(nxt)
            else:
                continue
            break
        if dst not in parent:
            return empty
        path_keys, edges, cur = [], [], dst
        while cur != src:
            prev, edge = parent[cur]  # type: ignore[misc]
            path_keys.append(cur)
            edges.append({"from": self.display_name(prev),
                          "to": self.display_name(cur),
                          "severity": edge["severity"],
                          "explanation": edge["explanation"]})
            cur = prev
        path_keys.append(src)
        path_keys.reverse()
        edges.reverse()
        return {"ok": True, "found": True,
                "path": [self.display_name(k) for k in path_keys],
                "hops": len(edges), "edges": edges}

    def get_icd10_edges(self, icd10_code: Any) -> list[dict[str, Any]]:
        if not isinstance(icd10_code, str):
            return []
        return list(self.icd10_edges.get(icd10_code.strip().upper(), []))

    def stats(self) -> dict[str, int]:
        edges = sum(len(v) for v in self.adjacency.values()) // 2
        return {"nodes": len(self.adjacency), "edges": edges,
                "icd10_codes": len(self.icd10_edges)}


_CURATED: list[tuple[str, str, str, str]] = [
    ("Warfarin", "Aspirin", "high", "Combined anticoagulant/antiplatelet effect raises major bleeding risk."),
    ("Warfarin", "Ibuprofen", "high", "NSAID plus warfarin raises GI bleeding risk and INR."),
    ("Warfarin", "Diclofenac", "high", "NSAID plus warfarin raises GI bleeding risk."),
    ("Warfarin", "Paracetamol", "moderate", "Regular paracetamol can potentiate warfarin and raise INR; monitor INR."),
    ("Warfarin", "Ciprofloxacin", "moderate", "Ciprofloxacin can raise INR and bleeding risk with warfarin."),
    ("Aspirin", "Ibuprofen", "moderate", "Ibuprofen can blunt aspirin's antiplatelet effect and add GI bleeding risk."),
    ("Aspirin", "Clopidogrel", "high", "Dual antiplatelet therapy raises major bleeding risk."),
    ("Clopidogrel", "Omeprazole", "moderate", "Omeprazole (CYP2C19) may reduce clopidogrel activation; consider pantoprazole."),
    ("Methotrexate", "Ibuprofen", "high", "NSAIDs reduce methotrexate clearance and raise toxicity risk."),
    ("Methotrexate", "Diclofenac", "high", "NSAIDs reduce methotrexate clearance and raise toxicity risk."),
    ("Lithium", "Ibuprofen", "high", "NSAIDs can raise lithium levels and cause toxicity."),
    ("Lithium", "Furosemide", "moderate", "Diuretics can raise lithium levels; monitor lithium and hydration."),
    ("Spironolactone", "Lisinopril", "high", "ACE inhibitor plus potassium-sparing diuretic raises hyperkalemia risk."),
    ("Enalapril", "Spironolactone", "high", "ACE inhibitor plus potassium-sparing diuretic raises hyperkalemia risk."),
    ("Simvastatin", "Clarithromycin", "high", "Clarithromycin (CYP3A4) raises simvastatin levels and rhabdomyolysis risk."),
    ("Simvastatin", "Amlodipine", "moderate", "Amlodipine raises simvastatin exposure; cap simvastatin dose."),
    ("Tramadol", "Sertraline", "high", "Combined serotonergic effect raises serotonin syndrome and seizure risk."),
    ("Tramadol", "Fluoxetine", "high", "Combined serotonergic effect raises serotonin syndrome and seizure risk."),
    ("Sildenafil", "Isosorbide Mononitrate", "high", "Nitrate plus PDE5 inhibitor can cause severe hypotension."),
    ("Metformin", "Ciprofloxacin", "moderate", "Ciprofloxacin can alter glucose control; monitor blood glucose with metformin."),
    ("Amlodipine", "Clarithromycin", "moderate", "Clarithromycin can raise amlodipine levels and hypotension risk."),
    ("Digoxin", "Furosemide", "moderate", "Loop-diuretic potassium/magnesium loss raises digoxin toxicity risk."),
    ("Digoxin", "Amiodarone", "high", "Amiodarone raises digoxin levels; reduce digoxin dose and monitor."),
    ("Theophylline", "Ciprofloxacin", "high", "Ciprofloxacin raises theophylline levels and toxicity risk."),
    ("Carbamazepine", "Clarithromycin", "high", "Clarithromycin raises carbamazepine levels and toxicity risk."),
]

_ICD10_EDGES: list[tuple[str, str, str, str]] = [
    ("I10", "Cardiology", "specialty", "Hypertension: cardiology review if uncontrolled."),
    ("I10", "Warfarin", "precaution", "Review bleeding risk before anticoagulation."),
    ("E11", "Endocrinology", "specialty", "Type 2 diabetes: endocrinology / diabetes clinic."),
    ("E11", "Metformin", "precaution", "Check renal function before metformin."),
    ("J45", "Pulmonology", "specialty", "Asthma: pulmonology if severe or uncontrolled."),
    ("J18", "Pulmonology", "specialty", "Pneumonia: respiratory review; escalate if hypoxic."),
    ("N18", "Nephrology", "specialty", "Chronic kidney disease: nephrology referral."),
    ("N18", "Ibuprofen", "precaution", "Avoid NSAIDs in CKD where possible."),
    ("N18", "Diclofenac", "precaution", "Avoid NSAIDs in CKD where possible."),
    ("K21", "Gastroenterology", "specialty", "GERD: gastroenterology if alarm features."),
    ("F32", "Psychiatry", "specialty", "Depressive episode: psychiatry / mental-health review."),
    ("M54", "Orthopedics", "specialty", "Back pain: orthopedics/physio; red flags escalate."),
]


def build_default_graph() -> InteractionGraph:
    graph = InteractionGraph()
    for drug_a, drug_b, severity, explanation in _CURATED:
        graph.add_interaction(drug_a, drug_b, severity, explanation)
    for code, target, edge_type, note in _ICD10_EDGES:
        graph.add_icd10_edge(code, target, edge_type, note)
    return graph


DEFAULT_GRAPH = build_default_graph()


def check_interactions(generics: list[str]) -> dict[str, Any]:
    return DEFAULT_GRAPH.check_interactions(generics)


def find_interaction_path(source: str, target: str) -> dict[str, Any]:
    return DEFAULT_GRAPH.find_interaction_path(source, target)
