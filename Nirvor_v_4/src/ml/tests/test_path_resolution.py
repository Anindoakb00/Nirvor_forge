"""Path-resolution and graceful-degradation tests for the prescription matcher."""
from __future__ import annotations

import shutil
from pathlib import Path

from ml_engine import prescription_matcher as pm
from ml_engine.prescription_matcher import PrescriptionMatcher

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def test_default_data_dir_is_package_anchored():
    assert pm.resolve_data_dir() == pm.DEFAULT_DATA_DIR
    assert pm.DEFAULT_DATA_DIR.name == "data"
    assert (pm.DEFAULT_DATA_DIR / "medicines_clean.csv").exists()


def test_env_override_wins_over_default(monkeypatch):
    monkeypatch.setenv("NIRVOR_DATA_DIR", str(DATA))
    assert pm.resolve_data_dir() == DATA
    assert pm.resolve_data_dir(DATA) == DATA  # explicit arg still wins


def test_missing_priors_degrades_to_flat_prior(tmp_path):
    shutil.copy(DATA / "medicines_clean.csv", tmp_path / "medicines_clean.csv")
    m = PrescriptionMatcher(tmp_path)  # no generic_priors.csv at all
    assert m.ready, m.load_error
    assert m.log_prior == {}
    assert m.match("Napa 500")["status"] in {"matched", "unknown"}


def test_empty_priors_file_does_not_crash(tmp_path):
    shutil.copy(DATA / "medicines_clean.csv", tmp_path / "medicines_clean.csv")
    (tmp_path / "generic_priors.csv").write_text("")
    m = PrescriptionMatcher(tmp_path)
    assert m.ready, m.load_error


def test_empty_medicines_file_is_unknown_not_crash(tmp_path):
    (tmp_path / "medicines_clean.csv").write_text(
        "brand_name,generic_name,strength,dosage_form,manufacturer\n"
    )
    m = PrescriptionMatcher(tmp_path)
    assert not m.ready
    assert m.match("Napa 500")["status"] == "unknown"


def test_get_matcher_singleton_identity_and_resolved_dir():
    from ml_engine.prescription_matcher import get_matcher

    assert get_matcher() is get_matcher()
    assert get_matcher(DATA) is get_matcher(str(DATA))


def test_per_file_env_override(monkeypatch, tmp_path):
    target = tmp_path / "custom_meds.csv"
    shutil.copy(DATA / "medicines_clean.csv", target)
    monkeypatch.setenv("NIRVOR_MEDICINES_CSV", str(target))
    monkeypatch.setenv("NIRVOR_GENERIC_PRIORS_CSV", str(DATA / "generic_priors.csv"))
    m = PrescriptionMatcher(tmp_path)  # tmp_path itself holds no CSVs
    assert m.ready, m.load_error
