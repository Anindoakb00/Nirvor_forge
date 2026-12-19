"""Integration tests for POST /api/forge/triage (FastAPI TestClient, no network)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_healthz():
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True


def test_forge_health_reports_matcher_ready():
    resp = client.get("/api/forge/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ready"] is True, body
    assert body["rows"] > 20_000


def test_triage_lines_matched_with_confidence():
    resp = client.post("/api/forge/triage",
                       json={"lines": ["Napa Extra 500mg", "Monas l0mg", "zzqqxx"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["matcher_ready"] is True and body["count"] == 3
    assert [e["status"] for e in body["entities"]] == ["matched", "matched", "unknown"]
    first = body["entities"][0]
    assert first["generic_name"] == "Paracetamol + Caffeine"
    assert first["strength"] and first["dosage_form"]
    assert 0.0 < first["confidence"] <= 1.0
    assert body["entities"][2]["generic_name"] == "unknown"
    assert body["entities"][2]["confidence"] == 0.0


def test_triage_text_block():
    resp = client.post("/api/forge/triage",
                       json={"text": "Rx\n1. Tab. Seclo 20mg\n2. Fexo 120\n"})
    assert resp.status_code == 200
    generics = [e["generic_name"] for e in resp.json()["entities"] if e["status"] == "matched"]
    assert "Omeprazole" in generics and "Fexofenadine Hydrochloride" in generics


def test_triage_bad_payloads_return_structured_errors_not_500():
    for payload in ({"wrong": 1}, {"lines": []}, {"text": ""}, ["not", "an", "object"]):
        resp = client.post("/api/forge/triage", json=payload)
        assert resp.status_code == 200, payload
        body = resp.json()
        assert body["ok"] is False and body["entities"] == [] and body["error"]


def test_triage_malformed_json_returns_structured_error_not_422():
    resp = client.post("/api/forge/triage", content="{not json",
                       headers={"Content-Type": "application/json"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False and body["entities"] == [] and body["count"] == 0


def test_triage_error_shape_is_normalized():
    resp = client.post("/api/forge/triage", json=["not", "an", "object"])
    body = resp.json()
    assert body["matcher_ready"] is False and body["count"] == 0


def test_triage_numbered_lines_are_cleaned():
    resp = client.post("/api/forge/triage",
                       json={"lines": ["1. Tab. Seclo 20mg", "Rx"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["count"] == 1


def test_triage_top_k_is_clamped():
    resp = client.post("/api/forge/triage", json={"lines": ["Seclo 20"], "top_k": 999})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert len(resp.json()["entities"][0]["alternatives"]) <= 9


def test_forge_health_reports_icd10_ready():
    body = client.get("/api/forge/health").json()
    assert body["icd10_ready"] is True, body
    assert body["icd10_codes"] == 22


def test_forge_icd10_matched_with_confidence():
    resp = client.post("/api/forge/icd10",
                       json={"symptoms": "fever, dry cough, shortness of breath", "top_k": 3})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["matcher_ready"] is True and body["count"] == 3
    assert body["status"] == "matched"
    assert body["codes"][0]["icd10_code"] != "unknown"
    assert 0.0 < body["codes"][0]["confidence"] <= 1.0


def test_forge_icd10_bad_payloads_return_structured_errors_not_500():
    for payload in ({"symptoms": 42}, ["not", "an", "object"]):
        resp = client.post("/api/forge/icd10", json=payload)
        assert resp.status_code == 200, payload
        body = resp.json()
        assert body["ok"] is False and body["codes"] == [] and body["count"] == 0
    for payload in ({"wrong": 1}, {"symptoms": ""}, {}):
        body = client.post("/api/forge/icd10", json=payload).json()
        assert body["ok"] is True and body["status"] == "unknown"
        assert body["codes"] and body["codes"][0]["icd10_code"] == "unknown"
