"""Step 6 — Empirical prior probability table for every unique generic.

    P(generic) = (count(generic) + alpha) / (N + alpha * V)        (Laplace / additive smoothing, alpha = 1)

    N = total clean records, V = number of unique generics.

Usage:
    python scripts/build_priors.py

Produces data/generic_priors.csv with columns:
    generic_name   – exact generic string from medicines_clean.csv
    brand_count    – number of distinct brand names carrying this generic
    raw_frequency  – number of product records (unsmoothed count)
    prior_prob     – Laplace-smoothed probability (column sums to 1.0)
    log_prior      – natural log of prior_prob (what the matcher adds to its score)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ALPHA = 1.0


def build(clean_path: Path, out_path: Path) -> pd.DataFrame:
    df = pd.read_csv(clean_path, keep_default_na=False)
    n, = df.shape[:1]
    agg = (df.groupby("generic_name")
             .agg(brand_count=("brand_name", "nunique"), raw_frequency=("brand_name", "size"))
             .reset_index())
    v = len(agg)
    agg["prior_prob"] = (agg.raw_frequency + ALPHA) / (n + ALPHA * v)
    agg["log_prior"] = np.log(agg.prior_prob)
    agg = agg.sort_values(["raw_frequency", "brand_count", "generic_name"], ascending=[False, False, True])
    agg = agg.reset_index(drop=True)

    # ---- verification
    assert abs(agg.prior_prob.sum() - 1.0) < 1e-9, agg.prior_prob.sum()
    assert (agg.prior_prob > 0).all()
    assert agg.raw_frequency.sum() == n
    assert agg.generic_name.is_unique and v == df.generic_name.nunique()

    agg.to_csv(out_path, index=False, float_format="%.10g")
    return agg


if __name__ == "__main__":
    pri = build(ROOT / "data" / "medicines_clean.csv", ROOT / "data" / "generic_priors.csv")
    print(f"{len(pri):,} generics; prior sums to {pri.prior_prob.sum():.12f}")
    print(pri.head(10).to_string(index=False))
    print("...\nsmallest prior:", pri.prior_prob.min(), "(", (pri.raw_frequency == 1).sum(), "singleton generics )")
    para = pri[pri.generic_name == "Paracetamol"]
    if len(para):
        r = para.iloc[0]
        print(f"Paracetamol rank {para.index[0] + 1}, prior {r.prior_prob:.4%}")
