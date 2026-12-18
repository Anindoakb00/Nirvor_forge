"""Run the whole ML data pipeline end to end.

    python scripts/run_pipeline.py            # Module 1 + Module 2 + tests
    python scripts/run_pipeline.py --tune     # also re-run the ICD-10 cross-validation grid (~3 min)

Module 1 needs data/medicines_raw.csv (see data/PROVENANCE.md).
Module 2 downloads its raw data if missing (scripts/fetch_icd10_data.py).
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
STEPS = [
    ("M1 Steps 3-4  clean medicines", [PY, "scripts/clean_data.py"]),
    ("M1 Step 5     EDA", [PY, "scripts/eda.py"]),
    ("M1 Step 6     priors", [PY, "scripts/build_priors.py"]),
    ("M1 Step 7     evaluate prescription matcher", [PY, "-m", "ml_engine.evaluate"]),
    ("M2            fetch ICD-10 + symptom data", [PY, "scripts/fetch_icd10_data.py"]),
    ("M2            clean ICD-10 data", [PY, "scripts/clean_icd10.py"]),
    ("M2            evaluate ICD-10 matcher", [PY, "-m", "ml_engine.evaluate_icd10"]),
    ("Tests         pytest (both modules)", [PY, "-m", "pytest", "-q"]),
]
if "--tune" in sys.argv:
    STEPS.insert(6, ("M2            tune ICD-10 matcher (5-fold CV)", [PY, "scripts/tune_icd10.py"]))

for label, cmd in STEPS:
    print(f"\n=== {label} ===", flush=True)
    if subprocess.run(cmd, cwd=ROOT).returncode != 0:
        sys.exit(f"FAILED at: {label}")
print("\nPipeline complete.")
