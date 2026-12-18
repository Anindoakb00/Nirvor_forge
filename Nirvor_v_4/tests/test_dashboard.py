"""Dashboard serving tests: the static UI must not shadow the API contract."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_dashboard_root_serves_html():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text
    assert "Nirvor" in body and "Clinical Triage" in body
    assert "/static/styles.css" in body and "/static/app.js" in body


def test_dashboard_static_assets_served():
    for path in ("/static/styles.css", "/static/app.js"):
        resp = client.get(path)
        assert resp.status_code == 200, path


def test_dashboard_js_uses_existing_api_contract():
    body = client.get("/static/app.js").text
    assert "/api/forge/triage" in body
    assert "/api/forge/health" in body
    assert "/healthz" in body


def test_api_endpoints_still_work_with_dashboard_mounted():
    assert client.get("/healthz").json()["ok"] is True
    health = client.get("/api/forge/health").json()
    assert health["ready"] is True and health["rows"] > 20_000
    triage = client.post(
        "/api/forge/triage",
        json={"lines": ["Napa Extra 500mg", "zzqqxx"]},
    ).json()
    assert triage["ok"] is True and triage["count"] == 2
    assert [e["status"] for e in triage["entities"]] == ["matched", "unknown"]
