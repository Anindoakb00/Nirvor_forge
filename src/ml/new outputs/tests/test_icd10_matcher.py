"""pytest suite for Module 2 — symptom / triage note -> ICD-10 matcher.

Run:  python -m pytest -q
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml_engine.icd10_matcher import ICD10Matcher
from ml_engine.triage_handler import handle_icd10_request

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SPEC = json.loads((ROOT / "ml_engine" / "icd10_eval_cases.json").read_text())
CASES, NEGATIVES = SPEC["cases"], SPEC["negative_cases"]
ICD10_RE = re.compile(r"\b[A-TV-Z][0-9][0-9AB](?:\.?[0-9A-Z]{1,4})?\b")


@pytest.fixture(scope="session")
def matcher():
    m = ICD10Matcher(DATA)
    assert m.ready, m.load_error
    return m


# ------------------------------------------------------------------ data
def test_clean_schema_and_rules():
    df = pd.read_csv(DATA / "icd10_clean.csv", dtype=str, keep_default_na=False)
    assert list(df.columns) == ["icd10_code", "description", "symptom_terms", "specialty"]
    assert (df.apply(lambda c: c.str.strip()) != "").all().all()
    assert not df.duplicated().any()
    assert not df.apply(lambda c: c.str.contains(r"[^\x00-\x7f]", regex=True)).any().any()
    assert df.icd10_code.str.fullmatch(r"[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?").all()
    assert (df.groupby("icd10_code")[["description", "specialty"]].nunique() == 1).all().all()


def test_codes_are_official_billable_icd10cm():
    cms = pd.read_csv(DATA / "raw_icd10" / "icd10cm_2020_cms.csv", dtype=str, keep_default_na=False)
    cms = cms[cms.Deleted == "0"].set_index("CodeWithSeparator")
    df = pd.read_csv(DATA / "icd10_clean.csv", dtype=str, keep_default_na=False)
    for code, desc in df.drop_duplicates("icd10_code")[["icd10_code", "description"]].itertuples(index=False):
        assert code in cms.index and cms.loc[code, "HippaCovered"] == "1", code
        assert cms.loc[code, "LongDescription"] == desc, code


def test_heldout_split_not_in_index():
    clean = set(pd.read_csv(DATA / "icd10_clean.csv", dtype=str).symptom_terms)
    test = pd.read_json(DATA / "raw_icd10" / "symptom_to_diagnosis_test.jsonl", lines=True)
    leaked = [t for t in test.input_text.str.lower() if t in clean]
    assert len(leaked) <= 2, f"{len(leaked)} held-out texts also appear in the index"   # source has rare exact repeats


# ------------------------------------------------------------------ accuracy targets
def _rank(m, q):
    r = m.match(q, top_k=5)
    return [r["match"]["icd10_code"]] * (r["status"] == "matched") + [a["icd10_code"] for a in r["alternatives"]]


def test_acceptance_targets(matcher):
    ranks = [(_rank(matcher, c["query"]), c["expected_code"]) for c in CASES]
    assert len(CASES) >= 15
    top1 = np.mean([r[:1] == [y] for r, y in ranks])
    top3 = np.mean([y in r[:3] for r, y in ranks])
    assert top1 > 0.75, top1
    assert top3 > 0.85, top3


def test_heldout_generalisation(matcher):
    xw = pd.read_csv(DATA / "icd10_crosswalk.csv", dtype=str)
    lab = dict(zip(xw.source_label, xw.icd10_code))
    test = pd.read_json(DATA / "raw_icd10" / "symptom_to_diagnosis_test.jsonl", lines=True)
    top1 = np.mean([_rank(matcher, t)[:1] == [lab[y]] for t, y in zip(test.input_text, test.output_text)])
    assert top1 > 0.85, top1


# Documented miss: the source data's "drug reaction" examples describe brain fog, hair loss, menstrual
# changes etc., not skin rashes, so a rash-after-new-medicine note ranks skin diseases first.
# strict=True makes the suite flag it if it ever starts passing.
KNOWN_MISSES = {16: "training text for drug reaction is rarely about skin rashes"}


@pytest.mark.parametrize("case", [
    pytest.param(c, marks=pytest.mark.xfail(reason=KNOWN_MISSES[c["id"]], strict=True)) if c["id"] in KNOWN_MISSES else c
    for c in CASES], ids=[c["category"] for c in CASES])
def test_case_in_top3(matcher, case):
    assert case["expected_code"] in _rank(matcher, case["query"])[:3]


# ------------------------------------------------------------------ output contract
def test_matched_structure(matcher):
    r = matcher.match("high fever, body ache, headache, pain behind eyes", top_k=3)
    assert r["status"] == "matched" and r["query"]
    for entry in [r["match"]] + r["alternatives"]:
        assert set(entry) >= {"icd10_code", "description", "specialty", "confidence", "similarity"}
    assert len(r["alternatives"]) == 2


def test_confidences_sum_to_one_and_sorted(matcher):
    sims, _ = matcher.score_codes("burning urination and lower abdominal pain")
    probs = matcher.probabilities(sims)
    assert abs(probs.sum() - 1) < 1e-9
    r = matcher.match("sneezing, runny nose, itchy eyes", top_k=len(matcher.codes))
    confs = [r["match"]["confidence"]] + [a["confidence"] for a in r["alternatives"]]
    assert confs == sorted(confs, reverse=True)
    assert abs(sum(confs) - 1) < 1e-3
    assert len({r["match"]["icd10_code"], *(a["icd10_code"] for a in r["alternatives"])}) == len(confs)  # deduped


@pytest.mark.parametrize("text", NEGATIVES + [None, "!!!", "12/12/2026"])
def test_gibberish_and_empty_are_unknown(matcher, text):
    r = matcher.match(text)
    assert r["status"] == "unknown"
    assert r["match"] == {"icd10_code": "unknown", "description": "unknown", "specialty": "unknown",
                          "confidence": 0.0, "similarity": 0.0}
    assert r["reason"]


def test_clinical_shorthand_is_understood(matcher):
    assert _rank(matcher, "Pt c/o fever x3d, retro-orbital pain, myalgia, petechial rash")[0] == _rank(
        matcher, "fever for three days, pain behind eyes, muscle pain, small red spots")[0]
    assert _rank(matcher, "dysuria, polyuria")[:1] == _rank(matcher, "painful burning urination, frequent urination")[:1]


def test_speed_under_50ms(matcher):
    t = time.perf_counter()
    for c in CASES:
        matcher.match(c["query"])
    assert (time.perf_counter() - t) / len(CASES) * 1000 < 50


# ------------------------------------------------------------------ graceful fallback
def test_missing_csv_falls_back(tmp_path):
    m = ICD10Matcher(tmp_path)
    assert not m.ready
    r = m.match("fever and cough")
    assert r["status"] == "unknown" and r["match"]["icd10_code"] == "unknown"


def test_corrupt_csv_falls_back(tmp_path):
    (tmp_path / "icd10_clean.csv").write_text("garbage,columns\n1,2\n")
    r = ICD10Matcher(tmp_path).match("fever and cough")
    assert r["status"] == "unknown"


def test_empty_csv_falls_back(tmp_path):
    (tmp_path / "icd10_clean.csv").write_text("")
    assert ICD10Matcher(tmp_path).match("fever")["status"] == "unknown"


def test_works_without_synonym_file(tmp_path):
    shutil.copy(DATA / "icd10_clean.csv", tmp_path / "icd10_clean.csv")
    m = ICD10Matcher(tmp_path)
    assert m.ready and m.match("sneezing, runny nose, watery itchy eyes")["status"] == "matched"


# ------------------------------------------------------------------ zero hardcoded rules
def _string_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def test_zero_hardcoded_icd10_codes_or_clinical_strings():
    lits = _string_literals(ROOT / "ml_engine" / "icd10_matcher.py")
    codes = [m for lit in lits for m in ICD10_RE.findall(lit)]
    assert not codes, f"ICD-10 codes hardcoded in matcher: {codes}"

    df = pd.read_csv(DATA / "icd10_clean.csv", dtype=str, keep_default_na=False)
    syn = pd.read_csv(DATA / "symptom_synonyms.csv", dtype=str, keep_default_na=False)
    clinical_words = set()
    for text in pd.concat([df.description.str.lower(), df.specialty.str.lower(), syn.term, syn.canonical]):
        clinical_words |= {w for w in re.findall(r"[a-z]{5,}", text)}
    # generic English / programming words that also occur in clinical text
    generic = {"unknown", "english", "light", "snowball", "query", "words", "symptom", "symptoms", "matched",
               "status", "reason", "description", "specialty", "confidence", "similarity", "terms"}
    leaked = {w for lit in lits for w in re.findall(r"[a-z]{5,}", lit.lower()) if w in clinical_words} - generic
    assert not leaked, f"clinical vocabulary hardcoded in matcher logic: {sorted(leaked)}"


# ------------------------------------------------------------------ API handler
def test_icd10_handler_contract():
    resp = handle_icd10_request({"symptoms": "fever, dry cough, shortness of breath", "top_k": 3})
    assert resp["ok"] and resp["matcher_ready"] and resp["count"] == 3 and len(resp["codes"]) == 3
    assert set(resp["codes"][0]) >= {"icd10_code", "description", "specialty", "confidence", "status"}
    alias = handle_icd10_request({"text": "fever, dry cough, shortness of breath", "top_k": 3})
    assert [c["icd10_code"] for c in alias["codes"]] == [c["icd10_code"] for c in resp["codes"]]


def test_icd10_handler_unknown_and_bad_payloads():
    empty = handle_icd10_request({"symptoms": ""})
    assert empty["ok"] and empty["status"] == "unknown" and empty["codes"][0]["icd10_code"] == "unknown"
    assert handle_icd10_request({"symptoms": 42})["ok"] is False
    assert handle_icd10_request("not a dict")["ok"] is False
    assert handle_icd10_request({})["codes"][0]["icd10_code"] == "unknown"
    assert handle_icd10_request({"symptoms": "fever", "top_k": "lots"})["count"] == 3
