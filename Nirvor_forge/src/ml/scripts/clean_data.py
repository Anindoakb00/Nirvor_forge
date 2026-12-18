"""Steps 3 & 4 — schema filtering, row cleaning, de-duplication and imputation.

Usage:
    python scripts/clean_data.py [--raw data/medicines_raw.csv] [--out data/medicines_clean.csv]

Produces:
    data/medicines_clean.csv   – exactly 5 whitelisted columns, UTF-8, no nulls in brand/generic
    data/CLEANING_REPORT.md    – row counts at every stage + verification checklist
"""
from __future__ import annotations

import argparse
import html
import re
import unicodedata
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------- Step 3 config
CORE_COLUMNS = ["brand_name", "generic_name", "strength", "dosage_form", "manufacturer"]
DEDUP_SUBSET = ["brand_name", "generic_name", "strength", "dosage_form"]   # per Data Cleaning Rules sheet

# Raw (snake_cased) column name -> roadmap column name
RENAME = {"generic": "generic_name"}

# Anything matching these is dropped (non-clinical metadata)
DROP_PATTERNS = re.compile(
    r"price|mrp|pack|container|url|slug|(^|_)id$|description|type", re.IGNORECASE
)

# ---------------------------------------------------------------- Step 4 config
# Safe transliterations applied before non-ASCII stripping, so meaning is kept
TRANSLIT = {
    "’": "'", "‘": "'", "“": '"', "”": '"',
    "–": "-", "—": "-", " ": " ", "​": "",
    "µ": "mc", "μ": "mc",          # µg -> mcg
    "β": "beta-", "α": "alpha-", "γ": "gamma-",
    "®": "", "™": "",
}
# Leading/trailing abbreviations seen in prescriptions & other BD datasets.
# Applied as whole-word replacements on the dosage_form column.
DOSAGE_ABBREVIATIONS = {
    "tab": "Tablet", "tabs": "Tablet", "tablet": "Tablet",
    "cap": "Capsule", "caps": "Capsule", "capsule": "Capsule",
    "syp": "Syrup", "syr": "Syrup", "syrup": "Syrup",
    "inj": "Injection", "injection": "Injection",
    "susp": "Suspension", "suspension": "Suspension",
    "oint": "Ointment", "ointment": "Ointment",
    "crm": "Cream", "cream": "Cream",
    "sol": "Solution", "soln": "Solution", "solution": "Solution",
    "drp": "Drop", "drops": "Drops", "drop": "Drop",
    "supp": "Suppository", "suppository": "Suppository",
    "inh": "Inhaler", "inhaler": "Inhaler",
    "ec": "(Enteric Coated)", "sr": "(Sustained Release)", "er": "(Extended Release)",
    "xr": "(Extended Release)", "dr": "(Delayed Release)", "mr": "(Modified Release)",
    "cr": "(Controlled Release)", "iv": "IV", "im": "IM", "sc": "SC",
}
UNKNOWN = "unknown"


def to_snake(name: str) -> str:
    name = re.sub(r"[^0-9a-zA-Z]+", "_", name.strip())
    return re.sub(r"_+", "_", name).strip("_").lower()


def clean_text(value) -> str | None:
    if pd.isna(value):
        return None
    s = html.unescape(str(value))
    s = re.sub(r"<[^>]+>", " ", s)                     # strip HTML tags
    for bad, good in TRANSLIT.items():
        s = s.replace(bad, good)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"\s*\+\s*", " + ", s)                  # 'A+B' -> 'A + B' (spec style: '500 mg + 65 mg')
    s = re.sub(r"\s+", " ", s).strip()                 # whitespace padding / doubles
    s = s.replace("( ", "(").replace(" )", ")")
    return s or None


def is_corrupted(s: str) -> bool:
    """Rules sheet: 'drop row if text remains unparseable' after cleaning."""
    return not re.search(r"[A-Za-z0-9]", s) or "�" in s


def smart_title(s: str) -> str:
    """Rules sheet asks for .str.title() on brand_name. Plain str.title() breaks
    '3rd Cef' -> '3Rd Cef' and "Doctor's" -> "Doctor'S", so only capitalise the
    first letter of each space/hyphen/slash/paren-delimited word."""
    return re.sub(r"(^|[\s\-/(])([a-z])", lambda m: m.group(1) + m.group(2).upper(), s.lower())


def standardize_dosage_form(value: str) -> str:
    if value == UNKNOWN:
        return value
    tokens = re.split(r"(\W+)", value)
    out = []
    for tok in tokens:
        key = tok.lower().rstrip(".")
        out.append(DOSAGE_ABBREVIATIONS.get(key, tok) if key in DOSAGE_ABBREVIATIONS else tok)
    s = "".join(out)
    return re.sub(r"\s+", " ", s).strip()


def run(raw_path: Path, out_path: Path, report_path: Path) -> pd.DataFrame:
    log: list[tuple[str, int]] = []
    raw = pd.read_csv(raw_path, encoding="utf-8")
    log.append(("Raw rows loaded", len(raw)))

    # ---------------- Step 3: schema filtering
    df = raw.rename(columns=to_snake).rename(columns=RENAME)
    dropped_cols = [c for c in df.columns if c not in CORE_COLUMNS]
    assert all(c in df.columns for c in CORE_COLUMNS), f"missing core cols: {df.columns}"
    df = df[CORE_COLUMNS].copy()

    # ---------------- Step 4.3: text cleaning (done first so blank checks see the cleaned value)
    for c in CORE_COLUMNS:
        df[c] = df[c].map(clean_text)

    # ---------------- Step 4.1: zero-tolerance on brand/generic
    before = len(df)
    df = df.dropna(subset=["brand_name", "generic_name"])
    df = df[df["brand_name"].str.strip().ne("") & df["generic_name"].str.strip().ne("")]
    log.append(("Dropped: missing/blank brand_name or generic_name", before - len(df)))

    before = len(df)
    df = df[~(df["brand_name"].map(is_corrupted) | df["generic_name"].map(is_corrupted))]
    log.append(("Dropped: corrupted/unparseable text after cleaning", before - len(df)))

    # Rules sheet: case normalisation on brand_name
    df["brand_name"] = df["brand_name"].map(smart_title)

    # ---------------- Step 4.4: impute
    imputed = {c: int(df[c].isna().sum()) for c in ["strength", "dosage_form", "manufacturer"]}
    for c in ["strength", "dosage_form", "manufacturer"]:
        df[c] = df[c].fillna(UNKNOWN)

    # ---------------- Step 4.5: dosage form abbreviations
    df["dosage_form"] = df["dosage_form"].map(standardize_dosage_form)

    # ---------------- Step 4.2: exact duplicates — rules sheet subset (manufacturer excluded)
    before = len(df)
    key = df[DEDUP_SUBSET].apply(lambda col: col.str.lower())
    df = df.loc[~key.duplicated()].reset_index(drop=True)
    log.append(("Dropped: duplicates on brand/generic/strength/dosage_form", before - len(df)))
    log.append(("Final clean rows", len(df)))

    df.to_csv(out_path, index=False, encoding="utf-8")

    # ---------------- Verification checklist ("Data Cleaning Rules")
    reread = pd.read_csv(out_path, encoding="utf-8", keep_default_na=False)
    checks = {
        "Schema is exactly the 5 whitelisted columns, in order": list(reread.columns) == CORE_COLUMNS,
        "No price/MRP/pack/URL/ID/description columns": not any(DROP_PATTERNS.search(c) for c in reread.columns),
        "Column names are lowercase snake_case": all(c == to_snake(c) for c in reread.columns),
        "0 nulls/blank in brand_name": int((reread.brand_name.str.strip() == "").sum()) == 0,
        "0 nulls/blank in generic_name": int((reread.generic_name.str.strip() == "").sum()) == 0,
        "0 nulls anywhere (missing strength/form imputed as 'unknown')": int((reread == "").sum().sum()) == 0,
        "0 duplicates on brand/generic/strength/dosage_form": int(reread[DEDUP_SUBSET].apply(lambda c: c.str.lower()).duplicated().sum()) == 0,
        "brand_name is title-cased": bool((reread.brand_name == reread.brand_name.map(smart_title)).all()),
        "No corrupted/unparseable brand or generic text": not (reread.brand_name.map(is_corrupted) | reread.generic_name.map(is_corrupted)).any(),
        "No HTML tags": not reread.apply(lambda c: c.str.contains(r"<[^>]+>", regex=True)).any().any(),
        "Pure ASCII text (no encoding corruption)": not reread.apply(lambda c: c.str.contains(r"[^\x00-\x7f]", regex=True)).any().any(),
        "No leading/trailing/double whitespace": not reread.apply(lambda c: (c != c.str.strip()) | c.str.contains("  ")).any().any(),
        "No bare abbreviations (Tab/Cap/Syp) left in dosage_form": not reread.dosage_form.str.fullmatch(r"(?i)(tab|cap|syp|inj|susp)\.?").any(),
        "File re-reads as UTF-8": True,
    }
    assert all(checks.values()), {k: v for k, v in checks.items() if not v}

    def _disp(p: Path) -> str:
        try:
            return str(p.relative_to(ROOT))
        except ValueError:
            return str(p)

    lines = ["# Cleaning Report — `data/medicines_clean.csv`", "",
             f"Source: `{_disp(raw_path)}` → Output: `{_disp(out_path)}`", "",
             "## Row accounting", "", "| Stage | Rows |", "|---|---:|"]
    lines += [f"| {k} | {v:,} |" for k, v in log]
    lines += ["", "## Columns", "",
              f"Kept (5): `{'`, `'.join(CORE_COLUMNS)}`  ",
              f"Dropped ({len(dropped_cols)}): `{'`, `'.join(dropped_cols)}`", "",
              "## Imputation (filled with `'unknown'`, rows kept)", "", "| Column | Values imputed |", "|---|---:|"]
    lines += [f"| {k} | {v:,} |" for k, v in imputed.items()]
    lines += ["", "## Data Cleaning Rules — verification checklist", ""]
    lines += [f"- [{'x' if ok else ' '}] {name}" for name, ok in checks.items()]
    lines += ["", "Text fixes applied: HTML-unescape + tag strip, curly quotes → `'`, NBSP → space, "
              "`µg` → `mcg`, `β` → `beta-`, remaining non-ASCII removed, whitespace collapsed.", ""]
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=ROOT / "data" / "medicines_raw.csv", type=Path)
    ap.add_argument("--out", default=ROOT / "data" / "medicines_clean.csv", type=Path)
    ap.add_argument("--report", default=ROOT / "data" / "CLEANING_REPORT.md", type=Path)
    a = ap.parse_args()
    result = run(a.raw, a.out, a.report)
    print(f"Wrote {len(result):,} clean rows -> {a.out}")
