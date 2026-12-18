"""pytest suite for the Nirvor_v_4 ML data pipeline and prescription matcher.

Run:  python -m pytest -q
"""
from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path

import pandas as pd
import pytest

from ml_engine.prescription_matcher import PrescriptionMatcher, parse_line
from ml_engine.triage_handler import handle_triage_request

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CASES = json.loads((ROOT / "ml_engine" / "eval_cases.json").read_text())["cases"]


@pytest.fixture(scope="session")
def matcher():
    m = PrescriptionMatcher(DATA)
    assert m.ready, m.load_error
    return m


# ------------------------------------------------------------------ data artifacts
def test_clean_schema_and_rules():
    df = pd.read_csv(DATA / "medicines_clean.csv", keep_default_na=False)
    assert list(df.columns) == ["brand_name", "generic_name", "strength", "dosage_form", "manufacturer"]
    assert (df.brand_name.str.strip() != "").all() and (df.generic_name.str.strip() != "").all()
    assert not df[["brand_name", "generic_name", "strength", "dosage_form"]].apply(lambda c: c.str.lower()).duplicated().any()
    assert not df.apply(lambda c: c.str.contains(r"[^\x00-\x7f]|<[^>]+>", regex=True)).any().any()
    assert len(df) > 20_000


def test_priors_are_a_proper_distribution():
    p = pd.read_csv(DATA / "generic_priors.csv")
    assert list(p.columns) == ["generic_name", "brand_count", "raw_frequency", "prior_prob", "log_prior"]
    assert abs(p.prior_prob.sum() - 1) < 1e-6
    assert (p.prior_prob > 0).all()                     # Laplace smoothing: no zero priors
    assert p.prior_prob.is_monotonic_decreasing or p.raw_frequency.is_monotonic_decreasing
    clean = pd.read_csv(DATA / "medicines_clean.csv", keep_default_na=False)
    assert p.raw_frequency.sum() == len(clean)
    assert set(p.generic_name) == set(clean.generic_name)


# ------------------------------------------------------------------ parser
@pytest.mark.parametrize("text,name,strengths,form", [
    ("Montair l0mg", "montair", ["10"], None),
    ("Zimax 5OO mg", "zimax", ["500"], None),
    ("Tab. Seclo-20", "seclo", ["20"], "tablet"),
    ("Nap4 500", "napa", ["500"], None),
    ("Syp. Ace 120 mg/5 ml", "ace", ["120", "5"], "syrup"),
])
def test_parse_line(text, name, strengths, form):
    p = parse_line(text)
    assert (p.name, p.strengths, p.form) == (name, strengths, form)


# ------------------------------------------------------------------ 15-case acceptance
@pytest.mark.parametrize("case", CASES, ids=[c["query"] for c in CASES])
def test_acceptance_case(matcher, case):
    r = matcher.match(case["query"])
    assert r["status"] == "matched"
    assert r["match"]["generic_name"] == case["expected_generic"]
    if case["expected_brand"]:
        assert r["match"]["brand_name"] == case["expected_brand"]


def test_acceptance_accuracy_above_90(matcher):
    hits = 0
    for c in CASES:
        m = matcher.match(c["query"])["match"]
        hits += m["generic_name"] == c["expected_generic"] and (not c["expected_brand"] or m["brand_name"] == c["expected_brand"])
    assert hits / len(CASES) > 0.90


def test_strength_selects_right_variant(matcher):
    assert matcher.match("Monas 4")["match"]["strength"] == "4 mg"
    assert matcher.match("Monas 10")["match"]["strength"] == "10 mg"


def test_confidences_are_probabilities(matcher):
    r = matcher.match("Seclo 20")
    confs = [r["match"]["confidence"]] + [a["confidence"] for a in r["alternatives"]]
    assert all(0 <= c <= 1 for c in confs) and confs == sorted(confs, reverse=True)


def test_gibberish_is_unknown(matcher):
    assert matcher.match("qxzvbwq")["status"] == "unknown"
    assert matcher.match("500 mg")["status"] == "unknown"
    assert matcher.match("")["status"] == "unknown"


# ------------------------------------------------------------------ architecture constraints
def _string_literals(path: Path) -> list[str]:
    """Every string literal in the module except docstrings."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def test_zero_hardcoded_drug_strings():
    """No brand or generic name from the dataset may appear as a string in matcher logic."""
    df = pd.read_csv(DATA / "medicines_clean.csv", keep_default_na=False)
    names = set(df.brand_name.str.lower()) | set(df.generic_name.str.lower())
    # dosage-form vocabulary words that also happen to be registered brand names (e.g. a brand called "Cream")
    vocabulary = {"tablet", "capsule", "syrup", "injection", "suspension", "ointment", "cream", "solution",
                  "spray", "lotion", "powder", "inhaler", "suppository", "drops", "drop", "sachet", "gel"}
    leaked = set()
    for lit in _string_literals(ROOT / "ml_engine" / "prescription_matcher.py"):
        low = lit.lower().strip()
        if low in names and low not in vocabulary:
            leaked.add(lit)
        leaked |= {w for w in re.findall(r"[a-z][a-z\-]{3,}", low) if w in names and w not in vocabulary}
    assert not leaked, f"drug strings found in matcher logic: {sorted(leaked)}"


def test_graceful_fallback_when_data_missing(tmp_path):
    m = PrescriptionMatcher(tmp_path)                       # empty dir: no CSVs
    assert not m.ready
    r = m.match("Napa 500")
    assert r["status"] == "unknown" and r["match"]["generic_name"] == "unknown"


def test_graceful_fallback_when_data_corrupt(tmp_path):
    (tmp_path / "medicines_clean.csv").write_text("not,a,valid\nfile")
    shutil.copy(DATA / "generic_priors.csv", tmp_path / "generic_priors.csv")
    r = PrescriptionMatcher(tmp_path).match("Napa 500")
    assert r["status"] == "unknown"


# ------------------------------------------------------------------ API handler (POST /api/forge/triage payload)
def test_triage_handler_batch():
    resp = handle_triage_request({"lines": ["Napa Extra 500mg", "Monas l0mg", "zzqqxx"]})
    assert resp["ok"] is True
    assert [e["status"] for e in resp["entities"]] == ["matched", "matched", "unknown"]
    assert resp["entities"][0]["generic_name"] == "Paracetamol + Caffeine"


def test_triage_handler_text_block_and_bad_payload():
    resp = handle_triage_request({"text": "Rx\n1. Tab. Seclo 20mg\n2. Fexo 120\n"})
    gens = [e["generic_name"] for e in resp["entities"] if e["status"] == "matched"]
    assert "Omeprazole" in gens and "Fexofenadine Hydrochloride" in gens
    bad = handle_triage_request({"wrong": 1})
    assert bad["ok"] is False and bad["entities"] == []
    # normalized error shape on every error path
    assert bad["matcher_ready"] is False and bad["count"] == 0 and "load_error" in bad


# ------------------------------------------------------------------ hardening regressions
def test_triage_top_k_infinity_does_not_raise(matcher):
    resp = handle_triage_request({"lines": ["Seclo 20"], "top_k": float("inf")})
    assert resp["ok"] is True and resp["count"] == 1


def test_triage_lines_are_cleaned_like_text():
    resp = handle_triage_request({"lines": ["1. Tab. Seclo 20mg", "Rx", "2) Napa 500"]})
    assert resp["ok"] is True and resp["count"] == 2
    assert resp["entities"][0]["input"] == "Tab. Seclo 20mg"


def test_triage_empty_lines_fall_back_to_text():
    resp = handle_triage_request({"lines": [], "text": "Napa 500"})
    assert resp["ok"] is True and resp["count"] == 1


def test_triage_no_space_prefix_and_inline_header():
    resp = handle_triage_request({"text": "1.Tab. Seclo 20mg\nRx: Fexo 120"})
    gens = [e["generic_name"] for e in resp["entities"] if e["status"] == "matched"]
    assert "Omeprazole" in gens and "Fexofenadine Hydrochloride" in gens


def test_match_coerces_non_string_and_clamps_top_k(matcher):
    assert matcher.match(123)["status"] == "unknown"  # type: ignore[arg-type]
    assert matcher.match(None)["status"] == "unknown"  # type: ignore[arg-type]
    assert matcher.match("Seclo 20", top_k=0)["status"] == "matched"
    assert matcher.match("Seclo 20", top_k="3")["status"] == "matched"  # type: ignore[arg-type]
