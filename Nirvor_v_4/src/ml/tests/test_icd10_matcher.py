"""pytest suite for the vendored Module 2 ICD-10 matcher (22-code set).

Covers the runtime contract without the large raw/CMS fixtures: schema,
output shape, graceful fallback, path resolution and the handler contract.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from ml_engine.icd10_matcher import ICD10Matcher, get_icd10_matcher, resolve_data_dir
from ml_engine.triage_handler import handle_icd10_request

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CASES = json.loads((ROOT / "ml_engine" / "icd10_eval_cases.json").read_text())["cases"]


@pytest.fixture(scope="session")
def matcher():
    m = ICD10Matcher(DATA)
    assert m.ready, m.load_error
    return m


def test_clean_schema():
    df = pd.read_csv(DATA / "icd10_clean.csv", dtype=str, keep_default_na=False)
    assert list(df.columns) == ["icd10_code", "description", "symptom_terms", "specialty"]
    assert len(df) > 800
    assert len(df.icd10_code.unique()) == 22


def test_crosswalk_matches_22_codes():
    xw = pd.read_csv(DATA / "icd10_crosswalk.csv", dtype=str)
    clean = set(pd.read_csv(DATA / "icd10_clean.csv", dtype=str).icd10_code.unique())
    assert set(xw.icd10_code) == clean


def test_matched_structure(matcher):
    r = matcher.match("high fever, body ache, headache, pain behind eyes", top_k=3)
    assert r["status"] == "matched"
    assert r["match"]["icd10_code"] != "unknown"
    assert len(r["alternatives"]) == 2
    confs = [r["match"]["confidence"]] + [a["confidence"] for a in r["alternatives"]]
    assert abs(sum(confs) - 1) < 1e-3


def test_acceptance_spot_check(matcher):
    hits = 0
    for case in CASES[:10]:
        r = matcher.match(case["query"], top_k=3)
        ranked = [r["match"]["icd10_code"]] + [a["icd10_code"] for a in r["alternatives"]]
        hits += case["expected_code"] in ranked
    assert hits >= 7


def test_gibberish_and_empty_are_unknown(matcher):
    for text in ("qxzvbwq zzkj", "i want to buy a new car tomorrow", "1234567890", "", "!!!", None):
        r = matcher.match(text)
        assert r["status"] == "unknown"
        assert r["match"]["icd10_code"] == "unknown"


def test_missing_csv_falls_back(tmp_path):
    m = ICD10Matcher(tmp_path)
    assert not m.ready
    assert m.match("fever and cough")["status"] == "unknown"


def test_works_without_synonym_file(tmp_path):
    shutil.copy(DATA / "icd10_clean.csv", tmp_path / "icd10_clean.csv")
    m = ICD10Matcher(tmp_path)
    assert m.ready


def test_env_override_wins(monkeypatch, tmp_path):
    shutil.copy(DATA / "icd10_clean.csv", tmp_path / "icd10_clean.csv")
    shutil.copy(DATA / "symptom_synonyms.csv", tmp_path / "symptom_synonyms.csv")
    monkeypatch.setenv("NIRVOR_DATA_DIR", str(tmp_path))
    assert resolve_data_dir() == tmp_path.resolve()
    assert get_icd10_matcher() is get_icd10_matcher()


def test_icd10_handler_contract():
    resp = handle_icd10_request({"symptoms": "fever, dry cough, shortness of breath", "top_k": 3})
    assert resp["ok"] and resp["matcher_ready"] and resp["count"] == 3
    assert set(resp["codes"][0]) >= {"icd10_code", "description", "specialty", "confidence", "status"}
    alias = handle_icd10_request({"text": "fever, dry cough, shortness of breath", "top_k": 3})
    assert [c["icd10_code"] for c in alias["codes"]] == [c["icd10_code"] for c in resp["codes"]]


def test_icd10_handler_unknown_and_bad_payloads():
    empty = handle_icd10_request({"symptoms": ""})
    assert empty["ok"] and empty["status"] == "unknown"
    assert empty["codes"][0]["icd10_code"] == "unknown"
    assert handle_icd10_request({"symptoms": 42})["ok"] is False
    assert handle_icd10_request("not a dict")["ok"] is False
    assert handle_icd10_request({})["codes"][0]["icd10_code"] == "unknown"
