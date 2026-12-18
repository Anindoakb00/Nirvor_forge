"""Module 2 evaluation: acceptance cases, held-out test split, off-topic rejection, speed, calibration.

Usage:
    python -m ml_engine.evaluate_icd10

Writes ml_engine/icd10_evaluation_results.json.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from ml_engine.icd10_matcher import DEFAULT_DATA_DIR, ICD10Matcher

HERE = Path(__file__).resolve().parent
TOP1_TARGET, TOP3_TARGET = 0.75, 0.85


def ranked(result: dict) -> list[dict]:
    return ([result["match"]] if result["status"] == "matched" else []) + result.get("alternatives", [])


def run_acceptance(m: ICD10Matcher, cases: list[dict]) -> dict:
    rows = []
    for c in cases:
        r = m.match(c["query"], top_k=5)
        codes = [x["icd10_code"] for x in ranked(r)]
        rows.append({"id": c["id"], "category": c["category"], "query": c["query"], "expected_code": c["expected_code"],
                     "predicted_code": codes[0] if codes else "unknown",
                     "predicted_description": r["match"]["description"], "confidence": r["match"]["confidence"],
                     "top3": codes[:3], "top1_correct": bool(codes[:1] == [c["expected_code"]]),
                     "top3_correct": c["expected_code"] in codes[:3], "status": r["status"]})
    n = len(rows)
    t1 = sum(r["top1_correct"] for r in rows) / n
    t3 = sum(r["top3_correct"] for r in rows) / n
    return {"n_cases": n, "top1_accuracy": t1, "top3_accuracy": t3,
            "targets": {"top1": f">{TOP1_TARGET}", "top3": f">{TOP3_TARGET}"},
            "meets_targets": t1 > TOP1_TARGET and t3 > TOP3_TARGET, "cases": rows}


def run_heldout(m: ICD10Matcher, test_path: Path, crosswalk_path: Path) -> dict:
    xw = pd.read_csv(crosswalk_path, dtype=str, keep_default_na=False)
    label_to_code = dict(zip(xw.source_label.str.lower(), xw.icd10_code))
    test = pd.read_json(test_path, lines=True)
    hits1 = hits3 = unknown = 0
    per: dict[str, list[int]] = {}
    conf, correct, misses = [], [], []
    for _, r in test.iterrows():
        y = label_to_code[r.output_text.strip().lower()]
        res = m.match(r.input_text, top_k=5)
        codes = [x["icd10_code"] for x in ranked(res)]
        ok1, ok3 = codes[:1] == [y], y in codes[:3]
        hits1 += ok1
        hits3 += ok3
        unknown += res["status"] == "unknown"
        per.setdefault(y, [0, 0])
        per[y][0] += ok1
        per[y][1] += 1
        conf.append(res["match"]["confidence"])
        correct.append(ok1)
        if not ok1 and len(misses) < 20:
            misses.append({"text": r.input_text, "expected": y, "predicted": codes[:3]})
    n = len(test)
    # expected calibration error over 10 confidence bins
    conf, correct = np.array(conf), np.array(correct, dtype=float)
    bins = np.minimum((conf * 10).astype(int), 9)
    ece = sum(abs(correct[bins == b].mean() - conf[bins == b].mean()) * (bins == b).mean()
              for b in range(10) if (bins == b).any())
    return {"n": n, "source": "Gretel symptom_to_diagnosis TEST split (never used for building or tuning)",
            "top1_accuracy": hits1 / n, "top3_accuracy": hits3 / n, "unknown_rate": unknown / n,
            "expected_calibration_error": round(float(ece), 4),
            "top1_by_code": {k: {"correct": v[0], "n": v[1], "accuracy": round(v[0] / v[1], 3)} for k, v in sorted(per.items())},
            "sample_misses": misses}


def run_negatives(m: ICD10Matcher, texts: list[str]) -> dict:
    rows = [{"text": t, "status": (r := m.match(t))["status"], "reason": r.get("reason")} for t in texts]
    return {"n": len(rows), "rejected": sum(r["status"] == "unknown" for r in rows),
            "rejection_rate": sum(r["status"] == "unknown" for r in rows) / max(len(rows), 1), "cases": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=HERE / "icd10_evaluation_results.json")
    a = ap.parse_args()

    t0 = time.perf_counter()
    m = ICD10Matcher(DEFAULT_DATA_DIR)
    assert m.ready, m.load_error
    load_s = time.perf_counter() - t0
    spec = json.loads((HERE / "icd10_eval_cases.json").read_text())

    acceptance = run_acceptance(m, spec["cases"])
    heldout = run_heldout(m, DEFAULT_DATA_DIR / "raw_icd10" / "symptom_to_diagnosis_test.jsonl",
                          DEFAULT_DATA_DIR / "icd10_crosswalk.csv")
    negatives = run_negatives(m, spec.get("negative_cases", []))

    timings = []
    for c in spec["cases"] * 10:
        t = time.perf_counter()
        m.match(c["query"])
        timings.append((time.perf_counter() - t) * 1000)

    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data": {"rows": int(m.Xw.shape[0]), "codes": len(m.codes), "synonyms": len(m._syn_map)},
        "params": m.params.__dict__,
        "timing": {"load_seconds": round(load_s, 3), "ms_per_query_mean": round(float(np.mean(timings)), 2),
                   "ms_per_query_p95": round(float(np.percentile(timings, 95)), 2), "target_ms": 50},
        "acceptance": acceptance,
        "heldout_test": heldout,
        "off_topic_rejection": negatives,
    }
    a.out.write_text(json.dumps(out, indent=2), encoding="utf-8")

    print(f"Acceptance ({acceptance['n_cases']} cases): top-1 {acceptance['top1_accuracy']:.1%}, "
          f"top-3 {acceptance['top3_accuracy']:.1%}  (targets >75% / >85%: "
          f"{'PASS' if acceptance['meets_targets'] else 'FAIL'})")
    for r in acceptance["cases"]:
        mark = "PASS" if r["top1_correct"] else ("TOP3" if r["top3_correct"] else "FAIL")
        print(f"  [{mark}] {r['category']:<28} expected {r['expected_code']:<9} got {r['predicted_code']:<9} "
              f"conf={r['confidence']:.2f}")
    print(f"Held-out test (n={heldout['n']}): top-1 {heldout['top1_accuracy']:.1%}, top-3 {heldout['top3_accuracy']:.1%}, "
          f"calibration error {heldout['expected_calibration_error']:.3f}")
    print(f"Off-topic rejection: {negatives['rejected']}/{negatives['n']}")
    print(f"Speed: {out['timing']['ms_per_query_mean']} ms/query mean, p95 {out['timing']['ms_per_query_p95']} ms (target <50)")
    print(f"Wrote {a.out}")


if __name__ == "__main__":
    main()
