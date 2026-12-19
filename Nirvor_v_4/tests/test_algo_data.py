"""Schema, integrity and feature tests for the data-driven algo engine.

Integrity: every name, code and token in algo_engine/data must exist in the
reference datasets (medicines_clean.csv, the ICD-10 crosswalk). No-hardcoding:
an AST scan fails if any domain term from the CSVs appears as a string literal
in algo_engine/*.py.
"""
from __future__ import annotations

import ast
import csv
import math
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from algo_engine.assess import assess
from algo_engine.data_loader import SCHEMAS, data_report, load_table
from algo_engine.interaction_graph import build_default_graph
from algo_engine.normalizer import IngredientNormalizer, get_normalizer
from algo_engine.outbreak_detector import detect_signals, poisson_upper_tail
from algo_engine.routing_solver import build_default_router, rank_triage_queue
from algo_engine.trie_index import default_csv_path
from app.main import app

ENGINE_DIR = Path(__file__).resolve().parents[1] / "algo_engine"
DATA_DIR = ENGINE_DIR / "data"
CROSSWALK_CANDIDATES = [
    ENGINE_DIR.parents[1] / "src" / "ml" / "new outputs" / "data" / "icd10_crosswalk.csv",
    ENGINE_DIR.parent / "src" / "ml" / "data" / "icd10_crosswalk.csv",
]
client = TestClient(app)
NOW = 1_700_000_000.0
HOUR = 3600.0


def _rows(name):
    rows, status = load_table(name)
    assert status.loaded, (name, status.as_dict())
    return rows


@pytest.fixture(scope="module")
def medicine_generics() -> list[str]:
    path = default_csv_path()
    if not path.exists():
        pytest.skip("medicines_clean.csv not available")
    with path.open(encoding="utf-8", newline="") as handle:
        return sorted({row["generic_name"] for row in csv.DictReader(handle)})


@pytest.fixture(scope="module")
def ingredient_vocab(medicine_generics) -> set[str]:
    norm = get_normalizer()
    return {k for g in medicine_generics for k in norm.normalize(g).ingredients}


@pytest.fixture(scope="module")
def crosswalk() -> list[dict[str, str]]:
    path = next((p for p in CROSSWALK_CANDIDATES if p.exists()), None)
    if path is None:
        pytest.skip("icd10_crosswalk.csv not available")
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


# -- schema -------------------------------------------------------------------
@pytest.mark.parametrize("name", sorted(SCHEMAS))
def test_every_table_loads_with_required_columns(name):
    rows, status = load_table(name)
    assert status.loaded and status.error is None, status.as_dict()
    assert status.missing_required_columns == []
    assert status.skipped_rows == 0
    assert rows, f"{name} is empty"


def test_csv_hygiene_utf8_snake_case_no_duplicates():
    for schema in SCHEMAS.values():
        path = DATA_DIR / schema.filename
        text = path.read_text(encoding="utf-8")
        header = text.splitlines()[0].split(",")
        assert all(re.fullmatch(r"[a-z][a-z0-9_]*", h) for h in header), header
        lines = [line for line in text.splitlines()[1:] if line.strip()]
        assert len(lines) == len(set(lines)), f"duplicate rows in {schema.filename}"


def test_missing_file_and_missing_columns_are_reported_not_raised(tmp_path):
    (tmp_path / "interaction_edges.csv").write_text("drug_a,severity\nX,high\n", encoding="utf-8")
    report = data_report(tmp_path)
    edges = report["tables"]["interaction_edges"]
    assert edges["loaded"] is False
    assert edges["missing_required_columns"] == ["drug_b", "explanation"]
    assert report["tables"]["care_network"]["error"] == "file not found"
    assert any("drug_b" in gap for gap in report["gaps"])
    graph = build_default_graph(tmp_path)  # degrades to an empty graph
    assert graph.stats()["edges"] == 0
    assert graph.check_interactions(["X"])["conflicts"] == []
    router = build_default_router(tmp_path)
    assert router.compute_referral_route("a", "b")["found"] is False


def test_data_report_lists_known_gaps():
    gaps = data_report()["gaps"]
    # urgency bands are now populated, so no blank-urgency gap may remain ...
    assert not any("urgency" in g and "icd10_specialties.csv" in g for g in gaps)
    # ... while the known fixture_demo placeholders are still reported.
    assert any("interaction_edges.csv" in g and "fixture_demo" in g for g in gaps)
    assert any("icd10_links.csv" in g and "fixture_demo" in g for g in gaps)


def test_orphan_icd10_link_codes_are_documented_as_unmapped():
    ours = {r["icd10_code"] for r in _rows("icd10_specialties")}
    link_codes = {r["icd10_code"] for r in _rows("icd10_links")}
    orphans = sorted(lc for lc in link_codes
                     if not any(sc == lc or sc.startswith(lc) for sc in ours))
    assert set(orphans) == {"N18", "F32", "M54"}
    provenance = (DATA_DIR / "PROVENANCE.md").read_text(encoding="utf-8")
    assert "unmapped" in provenance.lower()
    for code in ("N18", "F32", "M54"):
        assert code in provenance


def test_every_data_row_is_labelled():
    for name in ("interaction_edges", "icd10_links", "care_network"):
        assert all(row.get("dataset") for row in _rows(name)), name
    for row in _rows("interaction_edges") + _rows("icd10_links"):
        if row["dataset"] == "fixture_demo":
            assert "unverified" in row["source"].lower()


# -- integrity against reference datasets ---------------------------------------
def test_salt_tokens_occur_in_medicine_generics(medicine_generics):
    words = {w for g in medicine_generics for w in re.findall(r"[a-z]+", g.lower())}
    missing = [r["token"] for r in _rows("salt_tokens") if r["token"] not in words]
    assert missing == []


def test_route_markers_occur_in_medicine_generics(medicine_generics):
    markers = {" ".join(m.lower().split()) for g in medicine_generics
               for m in re.findall(r"\(([^)]*)\)", g)}
    missing = [r["marker"] for r in _rows("route_markers") if r["marker"] not in markers]
    assert missing == []


def test_alias_targets_exist_in_dataset(ingredient_vocab):
    missing = [r["canonical"] for r in _rows("ingredient_aliases")
               if r["canonical"].lower() not in ingredient_vocab]
    assert missing == []


def test_interaction_drugs_exist_in_dataset(ingredient_vocab):
    norm = get_normalizer()
    missing = sorted({d for r in _rows("interaction_edges") for d in (r["drug_a"], r["drug_b"])
                      if norm.ingredient_key(d) not in ingredient_vocab})
    assert missing == []


def test_interaction_severities_are_known_levels():
    levels = {r["label"] for r in _rows("severity_levels")}
    assert {r["severity"].lower() for r in _rows("interaction_edges")} <= levels


def test_icd10_link_targets_resolve(ingredient_vocab):
    norm = get_normalizer()
    router = build_default_router()
    for row in _rows("icd10_links"):
        assert re.fullmatch(r"[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?", row["icd10_code"]), row
        if row["edge_type"] == "specialty":
            assert router.compute_referral_route(
                "primary_care", row["target"])["found"], row
        else:
            assert norm.ingredient_key(row["target"]) in ingredient_vocab, row


def test_icd10_specialties_match_crosswalk(crosswalk):
    ours = {r["icd10_code"]: r["specialty"] for r in _rows("icd10_specialties")}
    theirs = {r["icd10_code"]: r["specialty"] for r in crosswalk}
    assert ours == theirs


def test_every_crosswalk_code_has_a_referral_route(crosswalk):
    router = build_default_router()
    for row in crosswalk:
        route = router.route_for_icd10(row["icd10_code"])
        assert route["found"], row
        assert route["path"][-1].startswith("specialty:")


def test_urgency_table_covers_every_cost_class():
    columns = {f"{r.get('cost_class') or 'standard'}_multiplier" for r in _rows("care_network")}
    columns.discard("standard_multiplier")  # standard edges are never scaled
    for row in _rows("urgency_levels"):
        assert columns <= set(row), row


# -- no hardcoded domain strings --------------------------------------------------
def _domain_terms() -> set[str]:
    terms: set[str] = set()
    for row in _rows("interaction_edges"):
        terms |= {row["drug_a"], row["drug_b"]}
    for row in _rows("icd10_links"):
        terms |= {row["icd10_code"], row["target"]}
    for row in _rows("icd10_specialties"):
        terms |= {row["icd10_code"], row["specialty"], row.get("condition", "")}
    for row in _rows("salt_tokens"):
        terms.add(row["token"])
    for row in _rows("ingredient_aliases"):
        terms |= {row["alias"], row["canonical"]}
    norm = get_normalizer()
    terms |= {norm.ingredient_key(t) for t in list(terms)}
    return {t.lower() for t in terms if t and len(t) >= 3}


def _code_string_literals(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def test_no_domain_strings_hardcoded_in_engine_code():
    terms = _domain_terms()
    assert len(terms) > 50
    patterns = [(t, re.compile(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])")) for t in terms]
    offenders = []
    for path in sorted(ENGINE_DIR.glob("*.py")):
        for literal in _code_string_literals(path):
            low = literal.lower()
            offenders += [(path.name, literal) for t, p in patterns if p.search(low)]
    assert offenders == []


# -- normaliser --------------------------------------------------------------------
def test_normaliser_splits_combos_and_strips_salts():
    norm = IngredientNormalizer({"sodium", "magnesium", "hydrochloride", "chloride", "potassium"},
                                {"ophthalmic": "ophthalmic"}, {"acetaminophen": "paracetamol"})
    assert norm.normalize("Naproxen Sodium + Esomeprazole Magnesium").ingredients == [
        "naproxen", "esomeprazole"]
    assert norm.normalize("Potassium Chloride").ingredients == ["potassium chloride"]
    result = norm.normalize("Diclofenac Sodium (Ophthalmic)")
    assert result.ingredients == ["diclofenac"] and result.routes == ["ophthalmic"]
    assert norm.normalize("Calcium [Coral source] + Acetaminophen").ingredients == [
        "calcium", "paracetamol"]
    assert norm.normalize("X + x").ingredients == ["x"]
    for bad in (None, 42, "", "   ", "+"):
        assert norm.normalize(bad).ingredients == []


def test_default_normaliser_on_real_dataset_strings(medicine_generics):
    norm = get_normalizer()
    coverage = sum(1 for g in medicine_generics if norm.normalize(g).ingredients)
    assert coverage == len(medicine_generics)  # every dataset generic yields an ingredient


# -- interaction graph (data-driven behaviour) -----------------------------------------
def _edge_pair():
    row = _rows("interaction_edges")[0]
    return row["drug_a"], row["drug_b"], row["severity"].lower()


def test_salt_form_and_combo_inputs_reach_csv_nodes():
    a, b, severity = _edge_pair()
    graph = build_default_graph()
    salted = graph.check_interactions([f"{a} Sodium", f"{b} Hydrochloride (Oral)"])
    assert salted["count"] == 1 and salted["conflicts"][0]["severity"] == severity
    combo = graph.check_interactions([f"{a} + Caffeine", b])
    assert combo["count"] == 1
    assert combo["conflicts"][0]["dataset"] == "fixture_demo"


def test_conflict_inside_one_combination_product_is_marked():
    a, b, _ = _edge_pair()
    result = build_default_graph().check_interactions([f"{a} + {b}"])
    assert result["count"] == 1 and result["conflicts"][0]["same_product"] is True


def test_duplicate_ingredient_across_lines():
    a, _, _ = _edge_pair()
    result = build_default_graph().check_interactions([a, f"{a} + Caffeine"])
    assert result["duplicates"] == [{"ingredient": a, "inputs": [a, f"{a} + Caffeine"]}]


def test_icd10_lookup_falls_back_to_code_before_the_dot():
    graph = build_default_graph()
    code = _rows("icd10_links")[0]["icd10_code"]
    edges = graph.get_icd10_edges(f"{code}.9")
    assert edges and all(e["matched_code"] == code for e in edges)
    assert graph.get_icd10_edges("Q99.99") == []


# -- routing + queue ---------------------------------------------------------------
def test_route_steps_sum_to_total_and_urgency_changes_cost():
    router = build_default_router()
    specialty = _rows("icd10_specialties")[0]["specialty"]
    routine = router.compute_referral_route("primary_care", specialty, "routine")
    urgent = router.compute_referral_route("primary_care", specialty, "urgent")
    for route in (routine, urgent):
        assert route["found"]
        assert math.isclose(sum(s["cost"] for s in route["steps"]), route["total_cost"])
    assert routine["urgency_applied"] == "routine" and urgent["urgency_applied"] == "urgent"
    assert router.compute_referral_route("primary_care", specialty, "nonsense")[
        "urgency_applied"] == "routine"


def test_route_for_icd10_reports_urgency_source():
    router = build_default_router()
    code = _rows("icd10_specialties")[0]["icd10_code"]
    assert router.route_for_icd10(code)["urgency_source"] == "icd10_specialties.csv"
    assert router.route_for_icd10(code, urgency="urgent")["urgency_source"] == "request"
    assert router.route_for_icd10("Q99.99")["found"] is False
    assert router.route_for_icd10(None)["found"] is False  # type: ignore[arg-type]


def test_urgency_bands_differentiate_routing_and_queue():
    router = build_default_router()
    critical = next(r for r in _rows("icd10_specialties") if r["urgency"] == "critical")
    routine = next(r for r in _rows("icd10_specialties") if r["urgency"] == "routine")
    critical_route = router.route_for_icd10(critical["icd10_code"])
    routine_route = router.route_for_icd10(routine["icd10_code"])
    assert critical_route["found"] and routine_route["found"]
    assert critical_route["urgency"] == "critical" and routine_route["urgency"] == "routine"
    assert critical_route["total_cost"] != routine_route["total_cost"]
    ranked = rank_triage_queue([
        {"id": "routine-case", "severity": "low", "confidence": 0.9, "urgency": "routine"},
        {"id": "critical-case", "severity": "low", "confidence": 0.9, "urgency": "critical"},
    ])
    assert [c["id"] for c in ranked] == ["critical-case", "routine-case"]


def test_queue_interaction_severity_raises_priority_with_reasons():
    cases = [
        {"id": "plain", "severity": "low", "confidence": 0.5, "status": "matched"},
        {"id": "flagged", "severity": "low", "confidence": 0.99, "status": "matched",
         "interaction_severity": "high", "interacts_with": ["Other"]},
    ]
    ranked = rank_triage_queue(cases, explain=True)
    assert [c["id"] for c in ranked] == ["flagged", "plain"]
    assert any("interaction severity 'high' with Other" in r for r in ranked[0]["reasons"])
    assert any("OCR confidence 50%" in r for r in ranked[1]["reasons"])
    assert "reasons" not in rank_triage_queue(cases)[0]  # explain is opt-in


# -- outbreak ----------------------------------------------------------------------
def test_poisson_upper_tail_matches_closed_form():
    assert poisson_upper_tail(0, 3.0) == 1.0
    assert math.isclose(poisson_upper_tail(1, 1.0), 1 - math.exp(-1))
    expected = 1 - math.exp(-2) * (1 + 2 + 2)  # P(X >= 3 | 2)
    assert math.isclose(poisson_upper_tail(3, 2.0), expected)
    assert poisson_upper_tail(5, 0.0) == 0.0


def test_stateless_detection_with_multiple_baseline_windows():
    history = []
    for w in range(1, 4):  # three baseline windows with 2 cases each
        history += [{"icd10_code": "X01", "timestamp": NOW - w * 24 * HOUR - 60 - i}
                    for i in range(2)]
    history += [{"icd10_code": "X01", "timestamp": NOW - i * 60} for i in range(12)]
    history += [{"icd10_code": "Y02", "timestamp": NOW - 120}, {"bad": True}, "junk"]
    result = detect_signals(history, window_hours=24, baseline_windows=3, now=NOW)
    top = result["signals"][0]
    assert result["mode"] == "stateless" and result["rejected"] == 1
    assert top["icd10_code"] == "X01" and top["count"] == 12
    assert top["baseline_count"] == 2.0 and top["spike_ratio"] == 6.0
    assert top["significant"] is True and top["p_value"] < 1e-4
    single = next(s for s in result["signals"] if s["icd10_code"] == "Y02")
    assert single["significant"] is False


def test_stateless_detection_bad_input_is_safe():
    assert detect_signals(None)["signals"] == []
    assert detect_signals([], top_k="x", window_hours="y")["signals"] == []


# -- assess + API ----------------------------------------------------------------
def _entities():
    a, b, _ = _edge_pair()
    return [
        {"input": "line A", "generic_name": f"{a} Sodium", "status": "matched", "confidence": 0.9},
        {"input": "line B", "generic_name": f"{b} + Caffeine", "status": "matched", "confidence": 0.95},
        {"input": "line B2", "generic_name": b, "status": "matched", "confidence": 0.97},
        {"input": "zzqqxx", "generic_name": "unknown", "status": "unknown", "confidence": 0},
    ]


def test_assess_end_to_end():
    code = _rows("icd10_specialties")[0]["icd10_code"]
    history = [{"icd10_code": code, "timestamp": NOW - i * 60} for i in range(5)]
    result = assess({"entities": _entities(), "icd10_codes": [code, "unknown"],
                     "history": history, "now": NOW})
    assert result["ok"] and result["verified_count"] == 3
    assert result["skipped_unverified"] == [{"id": "zzqqxx", "status": "unknown"}]
    assert result["interactions"]["count"] == 1
    assert result["duplicates"] and result["provenance"]["contains_fixture_data"]
    assert [q["id"] for q in result["queue"]][0] == "zzqqxx"
    flagged = {q["id"] for q in result["queue"] if q.get("interaction_severity")}
    assert flagged == {"line A", "line B", "line B2"}
    conflict = result["interactions"]["conflicts"][0]
    assert conflict["lines_a"] == ["line A"] and conflict["lines_b"] == ["line B", "line B2"]
    assert result["duplicates"][0]["lines"] == ["line B", "line B2"]
    dup_line = next(q for q in result["queue"] if q["id"] == "line B2")
    assert any(r.startswith("same ingredient on another line") for r in dup_line["reasons"])
    assert result["conditions"][0]["referral"]["found"] is True
    assert len(result["conditions"]) == 1
    assert result["outbreak"]["signals"][0]["count"] == 5
    assert result["data_gaps"]


def test_assess_bad_and_empty_payloads():
    assert assess(["x"])["ok"] is False
    empty = assess({})
    assert empty["ok"] and empty["queue"] == [] and empty["outbreak"] is None
    junk = assess({"entities": "nope", "icd10_codes": 5, "history": "x"})
    assert junk["ok"] and junk["verified_count"] == 0


def test_assess_symptom_text_falls_back_to_icd10_prediction():
    result = assess({"entities": [], "symptoms": "fever, dry cough, shortness of breath"})
    assert result["ok"] and result["conditions"]
    assert result["icd10_predicted"] and result["icd10_predicted"]["status"] == "matched"
    explicit = assess({"entities": [], "icd10_codes": ["I10"],
                       "symptoms": "fever, dry cough, shortness of breath"})
    assert [c["icd10_code"] for c in explicit["conditions"]] == ["I10"]
    assert explicit["icd10_predicted"] is None


def test_api_assess_normalize_outbreak_route_health():
    body = client.post("/api/algo/assess", json={"entities": _entities()}).json()
    assert body["ok"] and body["interactions"]["count"] == 1
    norm = client.post("/api/algo/normalize", json={"generics": ["Warfarin Sodium", 3]}).json()
    assert norm["ok"] and norm["results"][0]["ingredients"]
    assert norm["results"][1]["ingredients"] == []
    assert client.post("/api/algo/normalize", json={}).json()["ok"] is False
    history = [{"icd10_code": "Z00", "timestamp": NOW - i} for i in range(4)]
    out = client.post("/api/algo/outbreak", json={"history": history, "now": NOW}).json()
    assert out["ok"] and out["mode"] == "stateless" and out["signals"][0]["count"] == 4
    code = _rows("icd10_specialties")[0]["icd10_code"]
    route = client.post("/api/algo/route", json={"icd10_code": code}).json()
    assert route["route"]["found"] and route["route"]["specialty"]
    health = client.get("/api/algo/health").json()
    assert health["data"]["gaps"] and health["components"]["routing_solver"]["specialties"] >= 13
    for path in ("/api/algo/assess", "/api/algo/normalize"):
        resp = client.post(path, json=["bad"])
        assert resp.status_code == 200 and resp.json()["ok"] is False
