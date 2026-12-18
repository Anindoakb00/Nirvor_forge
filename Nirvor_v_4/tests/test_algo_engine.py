"""Unit + API tests for the DSA algo engine (algo_engine/, /api/algo/*)."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from algo_engine.interaction_graph import InteractionGraph, build_default_graph
from algo_engine.outbreak_detector import OutbreakDetector
from algo_engine.routing_solver import rank_triage_queue
from algo_engine.trie_index import MedicineTrie
from app.main import app

client = TestClient(app)
NOW = 1_700_000_000.0
HOUR = 3600.0


# -- interaction graph ------------------------------------------------------
def test_check_interactions_flags_known_high_conflict():
    result = build_default_graph().check_interactions(["Warfarin", "Aspirin"])
    assert result["ok"] is True and result["count"] == 1
    conflict = result["conflicts"][0]
    assert conflict["severity"] == "high"
    assert {conflict["drug_a"], conflict["drug_b"]} == {"Warfarin", "Aspirin"}
    assert conflict["explanation"]


def test_check_interactions_is_case_insensitive_and_dedupes():
    result = build_default_graph().check_interactions(
        ["warfarin", "WARFARIN", " aspirin "])
    assert result["count"] == 1 and result["checked"] == 2


def test_check_interactions_empty_and_unknown_are_safe():
    graph = build_default_graph()
    assert graph.check_interactions([])["conflicts"] == []
    assert graph.check_interactions(None)["conflicts"] == []  # type: ignore[arg-type]
    unknown = graph.check_interactions(["zzqqxx-not-a-drug"])
    assert unknown["conflicts"] == [] and unknown["unknown"] == ["zzqqxx-not-a-drug"]
    assert graph.check_interactions(["Paracetamol"])["conflicts"] == []


def test_find_interaction_path_bfs_direct_and_multihop():
    graph = InteractionGraph()
    graph.add_interaction("DrugA", "DrugB", "high", "a-b")
    graph.add_interaction("DrugB", "DrugC", "low", "b-c")
    direct = graph.find_interaction_path("DrugA", "DrugB")
    assert direct["found"] is True and direct["hops"] == 1
    multi = graph.find_interaction_path("druga", "DRUGC")
    assert multi["found"] is True and multi["hops"] == 2
    assert multi["path"] == ["DrugA", "DrugB", "DrugC"]
    assert graph.find_interaction_path("DrugA", "DrugA")["hops"] == 0


def test_find_interaction_path_unknown_nodes_are_safe():
    graph = build_default_graph()
    for source, target in (("nope", "Warfarin"), ("Warfarin", "nope"), ("", "")):
        result = graph.find_interaction_path(source, target)
        assert result["found"] is False and result["path"] == []


def test_icd10_edges_lookup_is_safe():
    graph = build_default_graph()
    edges = graph.get_icd10_edges("n18")
    assert any(e["target"] == "Ibuprofen" for e in edges)
    assert graph.get_icd10_edges("Z99.9") == []
    assert graph.get_icd10_edges(None) == []  # type: ignore[arg-type]


# -- outbreak detector ------------------------------------------------------
def test_outbreak_detector_spike_vs_baseline():
    detector = OutbreakDetector()
    for i in range(2):  # baseline window: the 24h before the current one
        assert detector.record_case("J10", NOW - 30 * HOUR + i)
    for i in range(10):  # current window
        assert detector.record_case("J10", NOW - i * 60, region="dhaka")
    detector.record_case("A00", NOW - 60)
    signals = detector.get_top_signals(top_k=5, window_hours=24)
    assert signals[0]["icd10_code"] == "J10"
    assert signals[0]["count"] == 10 and signals[0]["baseline_count"] == 2
    assert signals[0]["spike_ratio"] == 5.0 and signals[0]["rising"] is True
    assert signals[0]["regions"] == ["dhaka"]


def test_outbreak_detector_empty_and_bad_input_are_safe():
    detector = OutbreakDetector()
    assert detector.get_top_signals() == []
    assert detector.record_case("", NOW) is False
    assert detector.record_case(None, NOW) is False  # type: ignore[arg-type]
    assert detector.get_top_signals(top_k=0) == []


# -- routing solver ---------------------------------------------------------
def test_compute_referral_route_dijkstra_finds_specialty():
    from algo_engine.routing_solver import build_default_router

    result = build_default_router().compute_referral_route(
        "primary_care", "Cardiology", urgency="routine")
    assert result["found"] is True
    assert result["path"][0] == "primary_care"
    assert result["path"][-1] == "specialty:cardiology"
    assert result["total_cost"] == 35.0  # 10 district + 25 specialty (or 10+15+10)


def test_compute_referral_route_unknown_nodes_are_safe():
    from algo_engine.routing_solver import build_default_router

    router = build_default_router()
    for start, target in (("moon_base", "cardiology"), ("primary_care", "astrology"),
                          ("", "")):
        result = router.compute_referral_route(start, target)
        assert result["found"] is False and result["path"] == []
        assert result["total_cost"] is None


def test_rank_triage_queue_orders_by_severity_confidence_urgency():
    cases = [
        {"id": "routine-clear", "severity": "low", "confidence": 0.99, "urgency": "routine"},
        {"id": "critical-blurry", "severity": "critical", "confidence": 0.40, "urgency": "urgent"},
        {"id": "critical-clear", "severity": "critical", "confidence": 0.95, "urgency": "urgent"},
    ]
    ranked = rank_triage_queue(cases)
    assert [c["id"] for c in ranked] == ["critical-blurry", "critical-clear", "routine-clear"]
    assert [c["priority_rank"] for c in ranked] == [1, 2, 3]
    assert ranked[0]["priority_score"] > ranked[-1]["priority_score"]


def test_rank_triage_queue_empty_and_bad_input_are_safe():
    assert rank_triage_queue([]) == []
    assert rank_triage_queue(None) == []  # type: ignore[arg-type]
    assert rank_triage_queue([{"id": "x"}, "junk", 42]) == [
        {"id": "x", "priority_score": 5.0, "priority_rank": 1}]


# -- trie index ---------------------------------------------------------------
def test_trie_prefix_search():
    trie = MedicineTrie()
    for name in ("Napa Extra", "Napa", "Naprosyn", "Seclo"):
        assert trie.insert(name) is True
    assert trie.insert("") is False
    assert trie.search_prefix("nap") == ["Napa", "Napa Extra", "Naprosyn"]
    assert trie.search_prefix("NAPA", limit=1) == ["Napa"]
    assert trie.search_prefix("zzz") == []
    assert trie.search_prefix("") == []
    assert trie.size == 4


# -- API ----------------------------------------------------------------------
def test_algo_health():
    resp = client.get("/api/algo/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["service"] == "algo_engine"
    assert body["components"]["interaction_graph"]["nodes"] > 10
    assert body["components"]["routing_solver"]["nodes"] > 10


def test_algo_interactions_api():
    resp = client.post("/api/algo/interactions",
                       json={"generics": ["Warfarin", "Aspirin", "zzqqxx"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["count"] == 1
    assert body["conflicts"][0]["severity"] == "high"
    assert body["unknown"] == ["zzqqxx"]
    empty = client.post("/api/algo/interactions", json={"generics": []}).json()
    assert empty["ok"] is True and empty["conflicts"] == []


def test_algo_outbreak_api_records_and_reports():
    ts = time.time()
    cases = [{"icd10_code": "U07.1", "timestamp": ts - i * 60, "region": "dhaka"}
             for i in range(6)]
    resp = client.post("/api/algo/outbreak", json={"cases": cases, "top_k": 3})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["recorded"] == 6
    assert any(s["icd10_code"] == "U07.1" and s["count"] >= 6 for s in body["signals"])


def test_algo_route_api_route_and_queue():
    resp = client.post("/api/algo/route", json={
        "start_node": "primary_care", "target_specialty": "cardiology",
        "urgency": "urgent",
        "cases": [{"id": "a", "severity": "low", "confidence": 0.9},
                  {"id": "b", "severity": "critical", "confidence": 0.5}]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["route"]["found"] is True
    assert [c["id"] for c in body["queue"]] == ["b", "a"]
    unknown = client.post("/api/algo/route", json={
        "start_node": "moon", "target_specialty": "astrology"}).json()
    assert unknown["route"]["found"] is False


def test_algo_bad_payloads_never_500():
    for path in ("/api/algo/interactions", "/api/algo/outbreak", "/api/algo/route"):
        resp = client.post(path, json=["not", "an", "object"])
        assert resp.status_code == 200, path
        assert resp.json()["ok"] is False


def test_forge_routes_untouched_by_algo_engine():
    assert client.get("/healthz").json()["ok"] is True
    health = client.get("/api/forge/health").json()
    assert health["ready"] is True and health["rows"] > 20_000
