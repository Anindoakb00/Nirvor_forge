"""Download the raw Module 2 data into data/raw_icd10/ and write data/ICD10_PROVENANCE.md.

Sources
  1. Gretel symptom_to_diagnosis (Apache-2.0) — canonical Hugging Face files; GitHub fallback:
     github.com/tunirsaha/agentic-ai-capstone-upgrad ("Overview + Dataset/dataset.zip", a datasets.save_to_disk
     copy of the same Hugging Face commit 722cfb0).
  2. CMS ICD-10-CM FY2020 code list (US public domain) — CSV conversion at github.com/Bobrovskiy/ICD-10-CSV.

Both splits are re-serialised with pandas so the bytes are comparable across sources; SHA-256 values are
checked against the copies the pipeline was verified with.

Usage:
    python scripts/fetch_icd10_data.py            # skips files that already exist
    python scripts/fetch_icd10_data.py --force
"""
from __future__ import annotations

import argparse
import hashlib
import io
import subprocess
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw_icd10"
HF = "https://huggingface.co/datasets/gretelai/symptom_to_diagnosis/resolve/main/{split}.jsonl"
GH_GRETEL = "https://github.com/tunirsaha/agentic-ai-capstone-upgrad"
GH_GRETEL_PATH = "Overview + Dataset/dataset.zip"
GH_GRETEL_SPARSE = "/Overview + Dataset/dataset.zip"
GH_CMS = "https://github.com/Bobrovskiy/ICD-10-CSV"
EXPECTED = {
    "symptom_to_diagnosis_train.jsonl": "3c3f389c44b74339af07fccc2b95cb7cbd27be185b5fe679e993311261c4efa9",
    "symptom_to_diagnosis_test.jsonl": "bea5c9b593871690f5c5a6c849f6823a69d35fa2af8bf0345ae8ce49b58faed3",
    "icd10cm_2020_cms.csv": "cd5fbd4db8ff7e98cb5e71ee4e93b64038717c260943bb74005762034c6a5168",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_split(df: pd.DataFrame, path: Path) -> None:
    df[["output_text", "input_text"]].to_json(path, orient="records", lines=True, force_ascii=False)


def gretel_from_hf() -> dict[str, pd.DataFrame]:
    out = {}
    for split in ("train", "test"):
        with urllib.request.urlopen(HF.format(split=split), timeout=60) as r:
            out[split] = pd.read_json(io.BytesIO(r.read()), lines=True)
    return out


def gretel_from_github(tmp: Path) -> dict[str, pd.DataFrame]:
    import pyarrow as pa

    repo = tmp / "gretel"
    subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", GH_GRETEL, str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "sparse-checkout", "set", "--no-cone", GH_GRETEL_SPARSE], check=True)
    with zipfile.ZipFile(repo / GH_GRETEL_PATH) as z:
        z.extractall(tmp / "gretel_zip")
    out = {}
    for split in ("train", "test"):
        arrow = next((tmp / "gretel_zip").rglob(f"{split}/data-00000-of-00001.arrow"))
        with pa.memory_map(str(arrow)) as src:
            out[split] = pa.ipc.open_stream(src).read_all().to_pandas()
    return out


def cms_from_github(tmp: Path, dest: Path) -> None:
    repo = tmp / "cms"
    subprocess.run(["git", "clone", "-q", "--depth", "1", GH_CMS, str(repo)], check=True)
    dest.write_bytes((repo / "2020" / "diagnosis.csv").read_bytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    sources = {}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        train_p, test_p = RAW / "symptom_to_diagnosis_train.jsonl", RAW / "symptom_to_diagnosis_test.jsonl"
        if a.force or not (train_p.exists() and test_p.exists()):
            try:
                splits = gretel_from_hf()
                src = "Hugging Face (canonical): https://huggingface.co/datasets/gretelai/symptom_to_diagnosis"
            except Exception as exc:
                print(f"Hugging Face unreachable ({type(exc).__name__}); using GitHub copy")
                splits = gretel_from_github(tmp)
                src = f"GitHub copy of HF commit 722cfb0: {GH_GRETEL} ({GH_GRETEL_PATH})"
            write_split(splits["train"], train_p)
            write_split(splits["test"], test_p)
        else:
            src = "already present (not re-downloaded)"
        sources["symptom_to_diagnosis_train.jsonl"] = sources["symptom_to_diagnosis_test.jsonl"] = src

        cms_p = RAW / "icd10cm_2020_cms.csv"
        if a.force or not cms_p.exists():
            cms_from_github(tmp, cms_p)
            sources["icd10cm_2020_cms.csv"] = f"{GH_CMS} (2020/diagnosis.csv), converted from cms.gov FY2020 files"
        else:
            sources["icd10cm_2020_cms.csv"] = "already present (not re-downloaded)"

    prov = ROOT / "data" / "ICD10_PROVENANCE.md"
    downloaded = any(not v.startswith("already present") for v in sources.values())
    if not downloaded and prov.exists():
        for name, expected in EXPECTED.items():
            ok = sha256(RAW / name) == expected
            print(f"{name:38} present; sha256 {'matches verified copy' if ok else 'DIFFERS from verified copy'}")
        print("Nothing downloaded; kept existing data/ICD10_PROVENANCE.md")
        return

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = []
    for name, expected in EXPECTED.items():
        p = RAW / name
        h = sha256(p)
        n = sum(1 for _ in open(p, encoding="utf-8")) - (1 if name.endswith(".csv") else 0)
        rows.append((name, n, h, h == expected, sources[name]))
        print(f"{name:38} rows={n:>6,}  sha256 {'matches verified copy' if h == expected else 'DIFFERS from verified copy'}")

    L = ["# Module 2 Data Provenance — `data/raw_icd10/`", "",
         "| File | Rows | SHA-256 | Matches verified copy | Source |", "|---|---:|---|---|---|"]
    L += [f"| `{n}` | {r:,} | `{h[:16]}…` | {'yes' if ok else '**no**'} | {s} |" for n, r, h, ok, s in rows]
    L += ["", f"Fetched/checked: {ts}", "",
          "## Licences", "",
          "- **Gretel `symptom_to_diagnosis`** — Apache-2.0 (https://huggingface.co/datasets/gretelai/symptom_to_diagnosis). "
          "1,065 first-person symptom descriptions, 22 diagnoses; official split 853 train / 212 test. Only **train** "
          "is indexed; **test** is held out for evaluation.",
          "- **ICD-10-CM FY2020 code titles** — published by CMS/CDC (US government work, public domain). Used to validate "
          "every code and to supply the official description.",
          "- **`data/icd10_crosswalk.csv`** and **`data/symptom_synonyms.csv`** — curated for this project; every code "
          "is checked against the CMS list on each pipeline run. The mapping is a reasonable default, **not** a "
          "clinician-reviewed coding standard.", "",
          "## Not used, and why", "",
          "- Kaggle *Disease Symptom Prediction* (itachi9604): licence not stated on Kaggle; the author's GitHub copy is GPL-3.0.",
          "- NVIDIA GenerativeAIExamples copy of the Gretel data: redistributed under NVIDIA's non-commercial asset licence.",
          ""]
    prov.write_text("\n".join(L), encoding="utf-8")
    print("Wrote data/ICD10_PROVENANCE.md")


if __name__ == "__main__":
    main()
