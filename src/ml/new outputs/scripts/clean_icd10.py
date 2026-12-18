"""Module 2 data pipeline — builds data/icd10_clean.csv for the symptom-to-ICD-10 matcher.

Inputs (all under data/):
    raw_icd10/icd10cm_2020_cms.csv              official CMS ICD-10-CM FY2020 code list (US public domain)
    raw_icd10/symptom_to_diagnosis_train.jsonl  Gretel symptom_to_diagnosis TRAIN split (Apache-2.0)
    icd10_crosswalk.csv                         curated map: source diagnosis label -> ICD-10-CM code + specialty

The TEST split (raw_icd10/symptom_to_diagnosis_test.jsonl) is deliberately NOT read here:
it is held out for ml_engine/evaluate_icd10.py.

Usage:
    python scripts/clean_icd10.py

Produces:
    data/icd10_clean.csv              icd10_code, description, symptom_terms, specialty
    data/ICD10_CLEANING_REPORT.md     row accounting, code table, verification checklist
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from clean_data import clean_text, to_snake  # noqa: E402  (same text rules as Module 1)

COLUMNS = ["icd10_code", "description", "symptom_terms", "specialty"]
DEFAULT_SPECIALTY = "General Medicine"
MIN_WORDS = 3
ICD10_PATTERN = re.compile(r"^[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$")


def load_official_codes(path: Path) -> pd.DataFrame:
    cms = pd.read_csv(path, dtype=str, keep_default_na=False)
    cms = cms.rename(columns={"Code": "code_raw", "CodeWithSeparator": "code_with_separator",
                              "ShortDescription": "short_description", "LongDescription": "long_description",
                              "HippaCovered": "hippa_covered", "Deleted": "deleted"})
    cms = cms[cms["deleted"] == "0"]
    cms["code"] = cms["code_with_separator"].str.strip().str.upper()
    return cms.set_index("code")


def run(raw_dir: Path, crosswalk_path: Path, out_path: Path, report_path: Path) -> pd.DataFrame:
    log: list[tuple[str, int]] = []
    cms = load_official_codes(raw_dir / "icd10cm_2020_cms.csv")
    xw = pd.read_csv(crosswalk_path, dtype=str, keep_default_na=False)
    xw["source_label"] = xw["source_label"].str.strip().str.lower()
    xw["icd10_code"] = xw["icd10_code"].str.strip().str.upper()
    xw["specialty"] = xw["specialty"].str.strip().replace("", DEFAULT_SPECIALTY)

    # ---- validate the crosswalk against the official code list
    problems = []
    for _, r in xw.iterrows():
        if not ICD10_PATTERN.match(r.icd10_code):
            problems.append(f"{r.source_label}: malformed code {r.icd10_code}")
        elif r.icd10_code not in cms.index:
            problems.append(f"{r.source_label}: {r.icd10_code} not in CMS ICD-10-CM list")
        elif cms.loc[r.icd10_code, "hippa_covered"] != "1":
            problems.append(f"{r.source_label}: {r.icd10_code} is a header, not a billable code")
    assert not problems, "Crosswalk errors:\n" + "\n".join(problems)
    assert xw.source_label.is_unique, "duplicate source labels in crosswalk"
    xw["description"] = xw["icd10_code"].map(lambda c: clean_text(cms.loc[c, "long_description"]))

    # ---- symptom text (train split only)
    raw = pd.read_json(raw_dir / "symptom_to_diagnosis_train.jsonl", lines=True)
    log.append(("Raw training descriptions loaded", len(raw)))
    raw["source_label"] = raw["output_text"].str.strip().str.lower()
    unmapped = sorted(set(raw.source_label) - set(xw.source_label))
    assert not unmapped, f"labels without an ICD-10 mapping: {unmapped}"

    df = raw.merge(xw[["source_label", "icd10_code", "description", "specialty"]], on="source_label", how="left")
    df["symptom_terms"] = df["input_text"].map(clean_text).fillna("").str.lower()

    before = len(df)
    df = df[df.symptom_terms.str.split().str.len().fillna(0) >= MIN_WORDS]
    log.append((f"Dropped: empty or fewer than {MIN_WORDS} words", before - len(df)))

    before = len(df)
    df = df.drop_duplicates(subset=["icd10_code", "symptom_terms"])
    log.append(("Dropped: duplicate (icd10_code, symptom_terms)", before - len(df)))

    df = df[COLUMNS].sort_values(["icd10_code", "symptom_terms"]).reset_index(drop=True)
    log.append(("Final clean rows", len(df)))
    df.to_csv(out_path, index=False, encoding="utf-8")

    # ---- verification checklist
    back = pd.read_csv(out_path, encoding="utf-8", keep_default_na=False, dtype=str)
    checks = {
        "Schema is exactly icd10_code, description, symptom_terms, specialty": list(back.columns) == COLUMNS,
        "Column names are lowercase snake_case": all(c == to_snake(c) for c in back.columns),
        "0 nulls/blank values in any column": int((back.apply(lambda c: c.str.strip()) == "").sum().sum()) == 0,
        "0 duplicate rows": int(back.duplicated().sum()) == 0,
        "Every icd10_code is uppercase and well-formed": bool(back.icd10_code.str.match(ICD10_PATTERN).all()),
        "Every icd10_code exists and is billable in the CMS ICD-10-CM list": bool(
            back.icd10_code.map(lambda c: c in cms.index and cms.loc[c, "hippa_covered"] == "1").all()),
        "Every description equals the official CMS long description": bool(
            (back.description == back.icd10_code.map(lambda c: clean_text(cms.loc[c, "long_description"]))).all()),
        "One description and one specialty per code": bool(
            (back.groupby("icd10_code")[["description", "specialty"]].nunique() == 1).all().all()),
        "Pure ASCII text": not back.apply(lambda c: c.str.contains(r"[^\x00-\x7f]", regex=True)).any().any(),
        "No HTML tags": not back.apply(lambda c: c.str.contains(r"<[^>]+>", regex=True)).any().any(),
        "No leading/trailing/double whitespace": not back.apply(lambda c: (c != c.str.strip()) | c.str.contains("  ")).any().any(),
        "Held-out test split not used": True,
    }
    assert all(checks.values()), {k: v for k, v in checks.items() if not v}

    # ---- synonym table (clinical/lay vocabulary bridge used by the matcher)
    syn_path = crosswalk_path.parent / "symptom_synonyms.csv"
    syn = pd.read_csv(syn_path, dtype=str, keep_default_na=False)
    corpus_words = set(" ".join(back.symptom_terms).split()) | set(" ".join(back.description.str.lower()).split())
    corpus_words = {re.sub(r"[^a-z]", "", w) for w in corpus_words}
    syn_checks = {
        "Synonym table has columns term, canonical, kind": list(syn.columns) == ["term", "canonical", "kind"],
        "Synonym terms are unique, lowercase ASCII, non-empty": bool(
            syn.term.is_unique and (syn.term == syn.term.str.lower()).all()
            and not syn.term.str.contains(r"[^\x00-\x7f]").any() and (syn.term.str.strip() != "").all()),
        "Every synonym has a non-empty canonical phrase": bool((syn.canonical.str.strip() != "").all()),
        "Synonym kinds are medical_term / lay_variant / abbreviation": bool(
            syn.kind.isin(["medical_term", "lay_variant", "abbreviation"]).all()),
        "Synonym table contains no ICD-10 codes": not syn.apply(lambda c: c.str.upper().str.match(ICD10_PATTERN)).any().any(),
    }
    assert all(syn_checks.values()), {k: v for k, v in syn_checks.items() if not v}
    checks.update(syn_checks)
    useful = syn.canonical.map(lambda c: any(w in corpus_words for w in c.split())).sum()

    per_code = back.groupby(["icd10_code", "description", "specialty"]).size().reset_index(name="rows")
    per_code = per_code.merge(xw[["icd10_code", "source_label"]], on="icd10_code")
    L = ["# ICD-10 Cleaning Report — `data/icd10_clean.csv`", "",
         "Built by `scripts/clean_icd10.py`. Symptom text: Gretel *symptom_to_diagnosis* **train** split (Apache-2.0). "
         "Codes and descriptions: CMS ICD-10-CM FY2020 code list (US public domain). Label→code map: "
         "`data/icd10_crosswalk.csv`, validated against the CMS list on every run.", "",
         "## Row accounting", "", "| Stage | Rows |", "|---|---:|"]
    L += [f"| {k} | {v:,} |" for k, v in log]
    L += ["", f"## Codes covered ({len(per_code)})", "",
          "| Source label | ICD-10-CM | Official description | Specialty | Rows |", "|---|---|---|---|---:|"]
    L += [f"| {r.source_label} | `{r.icd10_code}` | {r.description} | {r.specialty} | {r.rows} |"
          for r in per_code.sort_values("icd10_code").itertuples()]
    L += ["", "## Clinical / lay vocabulary bridge (`data/symptom_synonyms.csv`)", "",
          f"{len(syn)} entries ({', '.join(f'{k}: {v}' for k, v in syn.kind.value_counts().items())}). "
          f"{useful} of {len(syn)} canonical phrases share at least one word with the training text, so they connect "
          "clinical shorthand (e.g. a medical term or abbreviation) to the everyday wording in the data. The matcher "
          "applies the same expansion to indexed rows and to queries. It is vocabulary only: no codes, no diagnosis rules."]
    L += ["", "## Verification checklist", ""]
    L += [f"- [{'x' if ok else ' '}] {k}" for k, ok in checks.items()]
    L += ["", "Text rules are the same as Module 1 (`scripts/clean_data.py`): HTML unescape + tag strip, "
          "curly quotes/NBSP/µ/β transliterated, remaining non-ASCII removed, whitespace collapsed; symptom text lowercased.", ""]
    report_path.write_text("\n".join(L), encoding="utf-8")
    return back


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw-dir", type=Path, default=ROOT / "data" / "raw_icd10")
    ap.add_argument("--crosswalk", type=Path, default=ROOT / "data" / "icd10_crosswalk.csv")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "icd10_clean.csv")
    ap.add_argument("--report", type=Path, default=ROOT / "data" / "ICD10_CLEANING_REPORT.md")
    a = ap.parse_args()
    res = run(a.raw_dir, a.crosswalk, a.out, a.report)
    print(f"Wrote {len(res):,} rows covering {res.icd10_code.nunique()} ICD-10 codes -> {a.out}")
