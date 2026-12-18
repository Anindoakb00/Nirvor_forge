"""Step 5 — Exploratory data analysis on data/medicines_clean.csv.

Usage:
    python scripts/eda.py

Produces:
    data/EDA_SUMMARY.md
    data/eda_charts/*.png
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CHARTS = DATA / "eda_charts"

# Chart style (single-series charts: one hue, recessive grid, text in text inks)
BLUE, TEXT, TEXT2, GRID = "#257de0", "#191919", "#666666", "#e6e6e6"

# Route grouping keys for dosage forms (dosage-form vocabulary, not drug names)
ROUTE_RULES = [
    ("Injectable", ("injection", "infusion", "intravitreal", "intracameral", "intraspinal")),
    ("Ophthalmic / Ear / Nasal", ("ophthalmic", "eye", "ocular", "ear", "nasal")),
    ("Inhaled", ("inhal", "inhaler", "nebuliser", "respirator")),
    ("Topical / Skin", ("cream", "ointment", "gel", "lotion", "topical", "shampoo", "scalp",
                        "rub", "soap", "bar", "scrub", "patch", "lacquer", "powder for solution")),
    ("Rectal / Vaginal", ("rectal", "vaginal", "suppository", "pessary")),
    ("Oral solid", ("tablet", "capsule", "granules", "microgranules", "film", "gum")),
    ("Oral liquid / powder", ("syrup", "suspension", "solution", "drops", "emulsion", "oral",
                              "powder", "liquid", "mouthwash", "paste")),
]


def route_of(form: str) -> str:
    f = form.lower()
    for route, keys in ROUTE_RULES:
        if any(k in f for k in keys):
            return route
    return "Other"


def style(ax):
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT2, labelsize=9, length=0)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def hbar(series: pd.Series, title: str, xlabel: str, path: Path, fmt="{:,.0f}"):
    fig, ax = plt.subplots(figsize=(8, 0.32 * len(series) + 1.2), dpi=150)
    y = np.arange(len(series))[::-1]
    ax.barh(y, series.values, color=BLUE, height=0.7, edgecolor="white", linewidth=1)
    ax.set_yticks(y, series.index, color=TEXT, fontsize=9)
    for yi, v in zip(y, series.values):
        ax.text(v, yi, " " + fmt.format(v), va="center", fontsize=8, color=TEXT2)
    ax.set_xlabel(xlabel, color=TEXT2, fontsize=9)
    ax.set_title(title, loc="left", color=TEXT, fontsize=11, fontweight="bold")
    style(ax)
    ax.set_xlim(0, series.max() * 1.15)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---:" if pd.api.types.is_numeric_dtype(df[c]) else "---" for c in cols) + "|"]
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            if isinstance(v, float):
                cells.append(f"{v:,.2f}")
            elif isinstance(v, (int, np.integer)):
                cells.append(f"{v:,}")
            else:
                cells.append(str(v))
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def main():
    CHARTS.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(DATA / "medicines_clean.csv", keep_default_na=False)
    n = len(df)

    # ---------- headline metrics
    metrics = {
        "Total clean rows (product SKUs)": n,
        "Unique brand names": df.brand_name.nunique(),
        "Unique generic names": df.generic_name.nunique(),
        "Unique manufacturers": df.manufacturer.nunique(),
        "Unique dosage forms": df.dosage_form.nunique(),
        "Rows with strength = 'unknown'": int((df.strength == "unknown").sum()),
        "Combination products (generic contains ' + ')": int(df.generic_name.str.contains(r" \+ ").sum()),
    }

    # ---------- top 20 generics
    g = df.groupby("generic_name").agg(records=("brand_name", "size"), unique_brands=("brand_name", "nunique"),
                                       manufacturers=("manufacturer", "nunique"))
    g = g.sort_values(["records", "unique_brands"], ascending=False)
    top20 = g.head(20).copy()
    top20["share_%"] = top20.records / n * 100
    top20["cumulative_%"] = top20["share_%"].cumsum()
    top20 = top20.reset_index().rename(columns={"generic_name": "generic"})
    top20.insert(0, "rank", range(1, 21))

    # ---------- active ingredient appearances incl. combinations
    ingredients = df.generic_name.str.split(r" \+ ").explode().str.strip()
    ing = ingredients.value_counts().head(15).rename_axis("ingredient").reset_index(name="rows_containing")
    ing["share_%"] = ing.rows_containing / n * 100

    # ---------- cardinality & skew
    skus_per_generic = g.records
    brands_per_generic = g.unique_brands
    generics_per_brand = df.groupby("brand_name").generic_name.nunique()
    skus_per_brand = df.groupby("brand_name").size()

    def describe(s: pd.Series) -> dict:
        return {"mean": s.mean(), "median": float(s.median()), "p90": float(s.quantile(0.9)),
                "max": int(s.max()), "skewness": float(s.skew())}

    card = pd.DataFrame({
        "SKUs per generic": describe(skus_per_generic),
        "Brands per generic": describe(brands_per_generic),
        "SKUs per brand": describe(skus_per_brand),
        "Generics per brand name": describe(generics_per_brand),
    }).T.reset_index().rename(columns={"index": "distribution"})
    card["max"] = card["max"].astype(int)

    sorted_counts = np.sort(skus_per_generic.values)
    cum = np.cumsum(sorted_counts) / sorted_counts.sum()
    trapz = getattr(np, "trapezoid", None) or np.trapz   # numpy 2.x / 1.x (Kaggle)
    gini = 1 - 2 * trapz(cum, dx=1 / len(cum))
    singletons = int((skus_per_generic == 1).sum())
    top_10pct = skus_per_generic.sort_values(ascending=False).head(int(len(g) * 0.10)).sum() / n
    ambiguous_brands = generics_per_brand[generics_per_brand > 1]
    amb_examples = (df[df.brand_name.isin(ambiguous_brands.sort_values(ascending=False).head(5).index)]
                    .groupby("brand_name").generic_name.unique().map(lambda a: "; ".join(sorted(a)[:4])))

    # ---------- dosage forms / routes / manufacturers
    forms = df.dosage_form.value_counts().head(15)
    routes = df.dosage_form.map(route_of).value_counts()
    mfr = df.manufacturer.value_counts().head(10).rename_axis("manufacturer").reset_index(name="records")
    mfr["share_%"] = mfr.records / n * 100

    # ---------- charts
    hbar(top20.set_index("generic")["records"], "Top 20 generics by product count", "Product SKUs in dataset",
         CHARTS / "top20_generics.png")
    hbar(routes, "Products by administration route", "Product SKUs", CHARTS / "routes.png")
    hbar(forms, "Top 15 dosage forms", "Product SKUs", CHARTS / "dosage_forms.png")

    fig, ax = plt.subplots(figsize=(8, 3.6), dpi=150)
    bins = np.unique(np.logspace(0, np.log10(skus_per_generic.max() + 1), 25).astype(int))
    ax.hist(skus_per_generic, bins=bins, color=BLUE, edgecolor="white", linewidth=1)
    ax.set_xscale("log")
    ax.set_xticks([1, 2, 5, 10, 20, 50, 100, 200, 340], ["1", "2", "5", "10", "20", "50", "100", "200", "340"])
    ax.minorticks_off()
    ax.set_xlabel("Product SKUs per generic (log scale)", color=TEXT2, fontsize=9)
    ax.set_ylabel("Number of generics", color=TEXT2, fontsize=9)
    ax.set_title("Long tail: most generics have only a handful of products", loc="left", color=TEXT,
                 fontsize=11, fontweight="bold")
    style(ax)
    ax.yaxis.grid(True, color=GRID, linewidth=0.8)
    ax.xaxis.grid(False)
    fig.tight_layout()
    fig.savefig(CHARTS / "skus_per_generic_hist.png")
    plt.close(fig)

    # ---------- markdown report
    para = g.loc["Paracetamol", "records"] if "Paracetamol" in g.index else 0
    para_any = int(ingredients.eq("Paracetamol").sum())
    L = ["# EDA Summary — Bangladesh Medicine Dataset", "",
         "Source: `data/medicines_clean.csv` (built by `scripts/clean_data.py` from `data/medicines_raw.csv`). "
         "Regenerate with `python scripts/eda.py`.", "",
         "## 1. Headline metrics", "", "| Metric | Value |", "|---|---:|"]
    L += [f"| {k} | {v:,} |" for k, v in metrics.items()]
    L += ["", "> One row = one marketed product (brand × strength × dosage form). A generic's count therefore "
          "measures how many products exist for it in the Bangladesh market, which is the empirical basis for the "
          "Step 6 priors.", "",
          "## 2. Top 20 generic compounds", "", "![Top 20 generics](eda_charts/top20_generics.png)", "",
          md_table(top20), "",
          f"The top 20 generics cover **{top20['cumulative_%'].iloc[-1]:.1f}%** of all products. Antibiotics dominate "
          "(cephalosporins, azithromycin, ciprofloxacin, amoxicillin, flucloxacillin), with proton-pump inhibitors "
          "(esomeprazole, omeprazole) and paracetamol close behind.", "",
          "### Active ingredients counted inside combinations too", "",
          "Splitting combination generics on ` + ` shows how often an ingredient appears anywhere:", "",
          md_table(ing), "",
          "## 3. Brand ↔ generic cardinality and skew", "", md_table(card), "",
          f"- **Gini coefficient** of products-per-generic: **{gini:.3f}** (0 = perfectly even, 1 = all in one generic).",
          f"- **{singletons:,} generics ({singletons / len(g) * 100:.1f}%) appear in exactly one product** — "
          "the long tail that needs Laplace smoothing so the matcher never assigns them zero probability.",
          f"- The top 10% of generics account for **{top_10pct * 100:.1f}%** of products.",
          f"- **{len(ambiguous_brands):,} brand names ({len(ambiguous_brands) / df.brand_name.nunique() * 100:.1f}%) "
          "map to more than one generic** — usually a different formulation of the same family, sometimes "
          "the same name used by two companies. Those are the cases where strength/form tokens and priors "
          "must break the tie.", "",
          "Most ambiguous brand names:", ""]
    L += [f"- **{b}** → {gens}" for b, gens in amb_examples.items()]
    L += ["", "![Distribution of products per generic](eda_charts/skus_per_generic_hist.png)", "",
          "## 4. Dosage forms and routes", "", "![Routes](eda_charts/routes.png)", "",
          md_table(routes.rename_axis("route").reset_index(name="records")), "",
          "![Dosage forms](eda_charts/dosage_forms.png)", "",
          "## 5. Manufacturers (top 10)", "", md_table(mfr), "",
          "## 6. Implications for the Bayesian prior (Step 6)", "",
          f"- **Paracetamol single-ingredient share is {para / n * 100:.2f}%** ({para:,} products); counting every "
          f"product that contains paracetamol it is {para_any / n * 100:.2f}% ({para_any:,}). The roadmap's "
          "4–5% estimate does not hold for this dataset: SKU counts favour antibiotics with many injectable "
          "and suspension variants. The prior is still computed exactly as specified; the top of the prior table "
          "is " + ", ".join(top20.generic.head(5)) + ".",
          "- The distribution is heavily right-skewed, so raw frequencies would let common generics overwhelm a "
          "close string match. The matcher therefore uses the **log prior as a small tie-breaker weight**, not as the "
          "main signal.",
          "- Laplace +1 smoothing lifts every one-product generic off zero.", ""]
    (DATA / "EDA_SUMMARY.md").write_text("\n".join(L), encoding="utf-8")
    print("Wrote data/EDA_SUMMARY.md and", len(list(CHARTS.glob('*.png'))), "charts")


if __name__ == "__main__":
    main()
