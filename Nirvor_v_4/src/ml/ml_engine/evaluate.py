"""Step 7 evaluation: 15-case acceptance suite + synthetic OCR-noise stress test.

Usage:
    python -m ml_engine.evaluate [--synthetic-n 1000] [--seed 42]

Writes ml_engine/evaluation_results.json.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

try:
    from ml_engine.prescription_matcher import PrescriptionMatcher, DEFAULT_DATA_DIR
except ImportError:  # run as `python ml_engine/evaluate.py` from src/ml
    from prescription_matcher import PrescriptionMatcher, DEFAULT_DATA_DIR  # type: ignore[no-redef]

HERE = Path(__file__).resolve().parent

# ----------------------------------------------------------------- synthetic OCR noise
OCR_SWAPS = {"o": "0", "l": "1", "i": "l", "a": "4", "e": "c", "s": "5", "b": "6", "g": "9",
             "m": "rn", "n": "h", "u": "v", "c": "e", "t": "f", "h": "b", "r": "n", "d": "cl"}
FORM_PREFIX = {"tablet": "Tab.", "capsule": "Cap.", "syrup": "Syp.", "injection": "Inj."}


def ocr_noise(name: str, rng: random.Random) -> tuple[str, str]:
    """Apply one realistic corruption to a brand name; returns (noisy, kind)."""
    kinds = ["swap", "swap", "delete", "duplicate", "truncate", "transpose", "case"]
    kind = rng.choice(kinds)
    chars = list(name)
    letters = [i for i, c in enumerate(chars) if c.isalpha()]
    if not letters:
        return name, "none"
    i = rng.choice(letters)
    if kind == "swap":
        cands = [j for j in letters if chars[j].lower() in OCR_SWAPS]
        if cands:
            j = rng.choice(cands)
            chars[j] = OCR_SWAPS[chars[j].lower()]
    elif kind == "delete" and len(letters) > 4:
        del chars[i]
    elif kind == "duplicate":
        chars.insert(i, chars[i])
    elif kind == "truncate" and len(name) >= 7:
        keep = max(4, int(len(name) * 0.7))
        chars = chars[:keep]
    elif kind == "transpose" and i + 1 < len(chars) and chars[i + 1].isalpha():
        chars[i], chars[i + 1] = chars[i + 1], chars[i]
    elif kind == "case":
        return name.upper() if rng.random() < 0.5 else name.lower(), kind
    else:
        kind = "none"
    return "".join(chars), kind


def make_line(row: pd.Series, rng: random.Random) -> tuple[str, str]:
    noisy, kind = ocr_noise(row.brand_name, rng)
    parts = []
    form = row.dosage_form.lower()
    for k, abbr in FORM_PREFIX.items():
        if k in form and rng.random() < 0.3:
            parts.append(abbr)
    parts.append(noisy)
    nums = re.findall(r"\d+(?:\.\d+)?", row.strength)
    if nums and rng.random() < 0.8:
        unit = rng.choice(["mg", " mg", "", ""])
        parts.append(nums[0] + unit)
    return " ".join(parts), kind


# ----------------------------------------------------------------- runners
def run_cases(m: PrescriptionMatcher, cases: list[dict]) -> dict:
    if not cases:
        raise SystemExit("eval_cases.json contains no cases")
    rows = []
    for c in cases:
        r = m.match(c["query"], top_k=5)
        best = r["match"]
        top_generics = [best["generic_name"]] + [a["generic_name"] for a in r.get("alternatives", [])]
        generic_ok = best["generic_name"] == c["expected_generic"]
        brand_ok = c["expected_brand"] is None or best.get("brand_name") == c["expected_brand"]
        rows.append({
            "id": c["id"], "query": c["query"], "noise": c["noise"],
            "expected_brand": c["expected_brand"], "expected_generic": c["expected_generic"],
            "predicted_brand": best.get("brand_name"), "predicted_generic": best["generic_name"],
            "predicted_strength": best["strength"], "predicted_dosage_form": best["dosage_form"],
            "confidence": best["confidence"], "status": r["status"],
            "generic_correct": generic_ok, "brand_correct": brand_ok, "top1_correct": generic_ok and brand_ok,
            "in_top5": c["expected_generic"] in top_generics,
            "alternatives": [{"brand": a.get("brand_name"), "generic": a["generic_name"], "confidence": a["confidence"]}
                             for a in r.get("alternatives", [])[:3]],
        })
    n = len(rows)
    return {
        "n_cases": n,
        "top1_accuracy": sum(r["top1_correct"] for r in rows) / n,
        "generic_top1_accuracy": sum(r["generic_correct"] for r in rows) / n,
        "top5_generic_recall": sum(r["in_top5"] for r in rows) / n,
        "passed": sum(r["top1_correct"] for r in rows),
        "target": ">0.90 top-1",
        "meets_target": sum(r["top1_correct"] for r in rows) / n > 0.90,
        "cases": rows,
    }


def run_synthetic(m: PrescriptionMatcher, n: int, seed: int) -> dict:
    if n < 0 or n > len(m.meds):
        raise SystemExit(f"--synthetic-n must be between 0 and {len(m.meds)} (got {n})")
    rng = random.Random(seed)
    sample = m.meds.sample(n=n, random_state=seed).reset_index(drop=True)
    stats = {"brand_top1": 0, "generic_top1": 0, "generic_top3": 0, "unknown": 0}
    by_kind: dict[str, list[int]] = {}
    failures = []
    for _, row in sample.iterrows():
        line, kind = make_line(row, rng)
        r = m.match(line, top_k=3)
        best = r["match"]
        gens = [best["generic_name"]] + [a["generic_name"] for a in r.get("alternatives", [])][:2]
        brand_ok = best.get("brand_name") == row.brand_name
        gen_ok = best["generic_name"] == row.generic_name
        stats["brand_top1"] += brand_ok
        stats["generic_top1"] += gen_ok
        stats["generic_top3"] += row.generic_name in gens
        stats["unknown"] += r["status"] == "unknown"
        by_kind.setdefault(kind, [0, 0])
        by_kind[kind][0] += gen_ok
        by_kind[kind][1] += 1
        if not gen_ok and len(failures) < 25:
            failures.append({"line": line, "true_brand": row.brand_name, "true_generic": row.generic_name,
                             "pred_brand": best.get("brand_name"), "pred_generic": best["generic_name"]})
    return {
        "n": n, "seed": seed,
        "method": "Random clean rows; brand name corrupted once (OCR glyph swap, deletion, duplication, "
                  "truncation to 70%, transposition or case change); 80% get the first strength number, "
                  "30% of tablets/capsules/syrups/injections get a Tab./Cap./Syp./Inj. prefix.",
        "brand_top1_accuracy": stats["brand_top1"] / n,
        "generic_top1_accuracy": stats["generic_top1"] / n,
        "generic_top3_accuracy": stats["generic_top3"] / n,
        "unknown_rate": stats["unknown"] / n,
        "generic_top1_by_noise_type": {k: {"accuracy": round(v[0] / v[1], 4), "n": v[1]} for k, v in sorted(by_kind.items())},
        "sample_failures": failures,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic-n", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=HERE / "evaluation_results.json")
    a = ap.parse_args()

    t0 = time.perf_counter()
    m = PrescriptionMatcher(DEFAULT_DATA_DIR)
    if not m.ready:
        raise SystemExit(f"matcher not ready: {m.load_error}")
    load_s = time.perf_counter() - t0
    cases = json.loads((HERE / "eval_cases.json").read_text())["cases"]

    t1 = time.perf_counter()
    acceptance = run_cases(m, cases)
    t2 = time.perf_counter()
    synthetic = run_synthetic(m, a.synthetic_n, a.seed) if a.synthetic_n else None
    t3 = time.perf_counter()

    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data": {"medicines_rows": len(m.meds), "generics_in_prior": len(m.log_prior)},
        "timing": {"load_seconds": round(load_s, 3),
                   "ms_per_query_acceptance": round((t2 - t1) / len(cases) * 1000, 2),
                   "ms_per_query_synthetic": round((t3 - t2) / max(a.synthetic_n, 1) * 1000, 2)},
        "acceptance_15_case": acceptance,
        "synthetic_stress_test": synthetic,
    }
    a.out.write_text(json.dumps(out, indent=2), encoding="utf-8")

    print(f"15-case acceptance: {acceptance['passed']}/{acceptance['n_cases']} "
          f"top-1 = {acceptance['top1_accuracy']:.1%} (target >90%: {'PASS' if acceptance['meets_target'] else 'FAIL'})")
    for r in acceptance["cases"]:
        mark = "PASS" if r["top1_correct"] else "FAIL"
        print(f"  [{mark}] {r['query']:<20} -> {str(r['predicted_brand']):<12} | {r['predicted_generic']:<28} "
              f"{r['predicted_strength']:<14} conf={r['confidence']:.2f}")
    if synthetic:
        print(f"Synthetic stress test (n={synthetic['n']}): generic top-1 {synthetic['generic_top1_accuracy']:.1%}, "
              f"top-3 {synthetic['generic_top3_accuracy']:.1%}, brand top-1 {synthetic['brand_top1_accuracy']:.1%}")
        for k, v in synthetic["generic_top1_by_noise_type"].items():
            print(f"  {k:<10} {v['accuracy']:.1%}  (n={v['n']})")
    print(f"Wrote {a.out}")


if __name__ == "__main__":
    main()
