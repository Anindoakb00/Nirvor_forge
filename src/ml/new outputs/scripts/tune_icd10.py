"""Choose ICD-10 matcher tunables by 5-fold cross-validation on the TRAINING rows only.

Neither the held-out test split nor ml_engine/icd10_eval_cases.json is touched here.

Usage:
    python scripts/tune_icd10.py          # prints the grid and the winner, writes data/ICD10_TUNING.md
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ml_engine.icd10_matcher import ICD10Matcher, with_params  # noqa: E402

SEED, K = 42, 5
WEIGHTS = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.5, 0.5, 0.0), (0.45, 0.45, 0.10), (0.6, 0.3, 0.1), (0.4, 0.4, 0.2)]
TOP_M = [1, 3, 5, 10]
STEMMERS = ["light", "snowball"]
TIE = 0.002
TEMPS = [0.01, 0.02, 0.03, 0.05, 0.08, 0.12]


def folds(df: pd.DataFrame) -> list[np.ndarray]:
    rng = np.random.default_rng(SEED)
    fold_of = np.empty(len(df), dtype=int)
    for _, idx in df.groupby("icd10_code").indices.items():
        idx = rng.permutation(idx)
        fold_of[idx] = np.arange(len(idx)) % K
    return [np.where(fold_of == k)[0] for k in range(K)]


def cv_scores(df, fold_idx, params):
    """Returns (top1, top3, list of code-similarity arrays, true indices) across all folds."""
    hits1 = hits3 = n = 0
    sims_all, truth = [], []
    for test_idx in fold_idx:
        train = df.drop(index=test_idx)
        m = ICD10Matcher(frame=train, params=params)
        assert m.ready, m.load_error
        for _, r in df.iloc[test_idx].iterrows():
            sims, _ = m.score_codes(r.symptom_terms)
            rank = np.argsort(-sims, kind="stable")
            t = m.codes.index(r.icd10_code)
            hits1 += rank[0] == t
            hits3 += t in rank[:3]
            n += 1
            sims_all.append(sims)
            truth.append(t)
    return hits1 / n, hits3 / n, sims_all, truth


def main():
    df = pd.read_csv(ROOT / "data" / "icd10_clean.csv", dtype=str, keep_default_na=False)
    fold_idx = folds(df)
    rows, runs = [], []
    for st, (ww, wc, wf), m in itertools.product(STEMMERS, WEIGHTS, TOP_M):
        p = with_params(w_word=ww, w_char=wc, w_fuzz=wf, top_m=m, stemmer=st)
        t1, t3, sims, truth = cv_scores(df, fold_idx, p)
        rows.append({"stemmer": st, "w_word": ww, "w_char": wc, "w_fuzz": wf, "top_m": m, "cv_top1": t1, "cv_top3": t3})
        runs.append((t1, t3, p, sims, truth))
        print(f"{st:8} w=({ww:.2f},{wc:.2f},{wf:.2f}) m={m:<2}  top1={t1:.3f}  top3={t3:.3f}", flush=True)

    # Selection: configs within TIE of the best CV top-1 (~2 of 849 rows) are statistically tied.
    # Ties go to (1) using all three signals (spec: TF-IDF + RapidFuzz), (2) the dependency-free light
    # stemmer, (3) higher top-3, (4) higher top-1.
    top = max(r[0] for r in runs)
    tied = [r for r in runs if r[0] >= top - TIE]
    best = max(tied, key=lambda r: (min(r[2].w_word, r[2].w_char, r[2].w_fuzz) > 0,
                                    r[2].stemmer == "light", round(r[1], 4), round(r[0], 4)))
    best = (None, best[2], best[3], best[4])

    _, p_best, sims, truth = best
    S, y = np.vstack(sims), np.array(truth)
    nll = {}
    for T in TEMPS:
        z = S / T
        z -= z.max(axis=1, keepdims=True)
        logp = z - np.log(np.exp(z).sum(axis=1, keepdims=True))
        nll[T] = float(-logp[np.arange(len(y)), y].mean())
    T_best = min(nll, key=nll.get)
    print(f"\nBest: {p_best}  -> temperature {T_best} (NLL {nll[T_best]:.3f})")

    grid = pd.DataFrame(rows).sort_values(["cv_top1", "cv_top3"], ascending=False)
    L = ["# ICD-10 matcher tuning (5-fold CV on training rows only)", "",
         f"Rows: {len(df)} · folds stratified by code · seed {SEED}. The held-out test split and the acceptance "
         "cases are not used here.", "", "## Grid (sorted)", "",
         "| stemmer | w_word | w_char | w_fuzz | top_m | CV top-1 | CV top-3 |", "|---|---:|---:|---:|---:|---:|---:|"]
    L += [f"| {r.stemmer} | {r.w_word} | {r.w_char} | {r.w_fuzz} | {r.top_m} | {r.cv_top1:.3f} | {r.cv_top3:.3f} |"
          for r in grid.itertuples()]
    L += ["", "## Softmax temperature (negative log-likelihood, lower is better)", "",
          "| T | NLL |", "|---:|---:|"] + [f"| {T} | {v:.3f} |" for T, v in nll.items()]
    L += ["", f"**Selected:** stemmer={p_best.stemmer}, w_word={p_best.w_word}, w_char={p_best.w_char}, w_fuzz={p_best.w_fuzz}, "
          f"top_m={p_best.top_m}, temperature={T_best}  ",
          f"Configurations within {TIE} of the best CV top-1 (about 2 of {len(df)} rows) are treated as tied. Ties go to "
          "(1) using all three signals, because the spec requires TF-IDF blended with RapidFuzz, then (2) the "
          "dependency-free light stemmer, then (3) higher top-3.", ""]
    (ROOT / "data" / "ICD10_TUNING.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()
