"""Nirvor_v_4 — dataset-backed prescription matcher (Step 7).

Resolves a noisy OCR'd prescription line (e.g. "Monas l0mg", "Azithro 500", "Tab. Seclo-20")
to a medicine in the Bangladesh medicine dataset.

Scoring is a small Bayesian model:

    log P(candidate | text)  ∝  β · (string_similarity − 1)          # OCR likelihood
                              + λ · log P(generic)                  # empirical prior (data/generic_priors.csv)
                              + log P(strength, form | candidate)   # does the brand come in that strength/form?

string_similarity blends
    • normalised Levenshtein similarity (whole name and prefix — doctors abbreviate),
    • token-set similarity (word order / extra words),
    • Double Metaphone similarity (sound-alike spellings, OCR letter confusions).

Design constraint: ZERO hardcoded drug strings. Every brand and generic comes from the CSVs.
The only vocabularies in this file are units, dosage-form abbreviations and OCR character
confusions, none of which name a medicine.
"""
from __future__ import annotations

import difflib
import math
import os
import re
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

try:  # pandas is the only hard runtime dependency; degrade to 'unknown' without it
    import pandas as pd
except ImportError:  # pragma: no cover
    pd = None  # type: ignore[assignment]
try:  # Double Metaphone (pip install metaphone); fall back so the matcher still runs offline
    from metaphone import doublemetaphone
except Exception:  # pragma: no cover - broken optional installs must not kill import
    try:
        import jellyfish

        def doublemetaphone(s):
            return jellyfish.metaphone(s), ""
    except Exception:
        def doublemetaphone(s):
            s = re.sub(r"(.)\1+", r"\1", s.upper())
            return (s[:1] + re.sub(r"[AEIOUYHW]", "", s[1:]))[:8], ""
try:  # rapidfuzz is preferred; a difflib fallback keeps the matcher importable without it
    from rapidfuzz import fuzz, process
    from rapidfuzz.distance import Levenshtein
except Exception:  # pragma: no cover - broken optional installs must not kill import
    class _LevenshteinFallback:
        @staticmethod
        def normalized_similarity(a: str, b: str) -> float:
            if a == b:
                return 1.0
            if not a or not b:
                return 0.0
            return difflib.SequenceMatcher(None, a, b).ratio()

    Levenshtein = _LevenshteinFallback  # type: ignore[assignment]

    class _FuzzFallback:
        @staticmethod
        def ratio(a: str, b: str) -> float:
            return Levenshtein.normalized_similarity(a, b) * 100.0

        @staticmethod
        def partial_ratio(a: str, b: str) -> float:
            if not a or not b:
                return 0.0
            short, long_ = (a, b) if len(a) <= len(b) else (b, a)
            best = 0.0
            for i in range(max(1, len(long_) - len(short) + 1)):
                best = max(best, Levenshtein.normalized_similarity(short, long_[i:i + len(short)]))
            return best * 100.0

        @staticmethod
        def token_set_ratio(a: str, b: str) -> float:
            ta, tb = set(a.split()), set(b.split())
            if not ta or not tb:
                return _FuzzFallback.ratio(a, b)
            joined = " ".join(sorted(ta & tb))
            return max(
                _FuzzFallback.ratio(joined, " ".join(sorted(ta))),
                _FuzzFallback.ratio(joined, " ".join(sorted(tb))),
                _FuzzFallback.ratio(" ".join(sorted(ta)), " ".join(sorted(tb))),
            )

        @staticmethod
        def WRatio(a: str, b: str) -> float:
            return max(_FuzzFallback.ratio(a, b), _FuzzFallback.token_set_ratio(a, b),
                       0.9 * _FuzzFallback.partial_ratio(a, b))

    fuzz = _FuzzFallback  # type: ignore[assignment]

    class _ProcessFallback:
        @staticmethod
        def extract(query, choices, scorer=None, limit=5):
            scorer = scorer or fuzz.WRatio
            scored = [(choice, float(scorer(query, choice)), i) for i, choice in enumerate(choices)]
            scored.sort(key=lambda t: (-t[1], t[2]))
            return scored[:limit]

    process = _ProcessFallback  # type: ignore[assignment]

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DATA_DIR_ENV = "NIRVOR_DATA_DIR"
MEDICINES_ENV = "NIRVOR_MEDICINES_CSV"
PRIORS_ENV = "NIRVOR_GENERIC_PRIORS_CSV"


def resolve_data_dir(data_dir: str | Path | None = None) -> Path:
    """Directory precedence: explicit argument, then $NIRVOR_DATA_DIR, then package data/.

    Per-file env vars ($NIRVOR_MEDICINES_CSV / $NIRVOR_GENERIC_PRIORS_CSV) override the
    individual file inside whichever directory wins here (see _data_file); that lets an
    operator point one CSV elsewhere without moving the whole data directory.
    """
    if data_dir is not None:
        return Path(data_dir).expanduser().resolve()
    override = os.environ.get(DATA_DIR_ENV, "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return DEFAULT_DATA_DIR


def _data_file(data_dir: Path, env_name: str, filename: str) -> Path:
    override = os.environ.get(env_name, "").strip()
    return Path(override).expanduser().resolve() if override else data_dir / filename

# ---------------------------------------------------------------------------- tunables
BETA = 20.0               # sharpness of the OCR likelihood
LAMBDA_PRIOR = 0.5        # weight of log P(generic)
STRENGTH_HIT = 0.0        # log-likelihood when the parsed strength exists for the candidate
STRENGTH_MISS = -1.5      # ... when it does not (penalty, not a veto — OCR may misread digits)
FORM_HIT, FORM_MISS = 0.0, -0.75
MIN_SIMILARITY = 0.62     # below this the line is reported as an unknown entity
RETRIEVE_K = 60           # candidates pulled per retrieval channel
VARIANT_DISCOUNT = 0.97   # a glyph-confusion rewrite must beat the literal reading by >3%

# ---------------------------------------------------------------------------- vocabularies (non-drug)
UNIT_PATTERN = r"(?:mg|mcg|ug|g|gm|ml|iu|%|mmol|meq)"
FORM_ABBREVIATIONS = {
    "tab": "tablet", "tabs": "tablet", "tablet": "tablet", "tablets": "tablet",
    "cap": "capsule", "caps": "capsule", "capsule": "capsule", "capsules": "capsule",
    "syp": "syrup", "syr": "syrup", "syrup": "syrup",
    "inj": "injection", "injection": "injection", "susp": "suspension", "suspension": "suspension",
    "drop": "drop", "drops": "drop", "gtt": "drop", "oint": "ointment", "ointment": "ointment",
    "cream": "cream", "crm": "cream", "gel": "gel", "supp": "suppository", "suppository": "suppository",
    "inh": "inhaler", "inhaler": "inhaler", "sachet": "powder", "powder": "powder",
    "sol": "solution", "solution": "solution", "spray": "spray", "lotion": "lotion",
}
# OCR confusions: a digit inside a word is probably a letter, a letter inside a number is probably a digit
DIGIT_TO_LETTER = str.maketrans({"0": "o", "1": "l", "3": "e", "4": "a", "5": "s", "8": "b", "6": "g", "7": "t"})
# multi-glyph OCR confusions (both directions are tried); character shapes, not drug names
GLYPH_CONFUSIONS = [("rn", "m"), ("m", "rn"), ("cl", "d"), ("vv", "w"), ("ii", "u"), ("nn", "m"), ("li", "h")]
LETTER_TO_DIGIT = str.maketrans({"o": "0", "O": "0", "l": "1", "I": "1", "i": "1", "|": "1", "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2"})


# ---------------------------------------------------------------------------- helpers
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()


def _squash(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


@lru_cache(maxsize=200_000)
def _metaphone(s: str) -> str:
    p, _ = doublemetaphone(_squash(s))
    return p or ""


def _variants(name: str) -> list[str]:
    """The query plus one-substitution OCR glyph-confusion variants (capped)."""
    out = [name]
    for a, b in GLYPH_CONFUSIONS:
        start = name.find(a)
        while start != -1 and len(out) < 12:
            out.append(name[:start] + b + name[start + len(a):])
            start = name.find(a, start + 1)
    return list(dict.fromkeys(out))


def _numbers(strength: str) -> frozenset[str]:
    """'500 mg + 65 mg' -> {'500', '65'}; '120 mg/5 ml' -> {'120', '5'}."""
    return frozenset(re.sub(r"\.0+$", "", n) for n in re.findall(r"\d+(?:\.\d+)?", strength))


@dataclass
class ParsedLine:
    raw: str
    name: str
    strengths: list[str] = field(default_factory=list)
    form: str | None = None


def parse_line(text: str) -> ParsedLine:
    """Split an OCR line into name / strength numbers / dosage form, repairing OCR digit-letter swaps."""
    raw = text
    s = text.replace("-", " ").replace("_", " ").replace("/", " ")
    s = re.sub(r"(?<=[A-Za-z])\.(?=\s|$)", " ", s)             # "Tab." -> "Tab "
    tokens = s.split()
    name_tokens, strengths, form = [], [], None
    for tok in tokens:
        low = tok.lower().strip(".,;:()")
        if not low:
            continue
        if low in FORM_ABBREVIATIONS and form is None:
            form = FORM_ABBREVIATIONS[low]
            continue
        # glued number+unit like "500mg", "l0mg", "5OO"
        m = re.fullmatch(rf"([0-9oOlIiSsBZz|.]+?)\s*({UNIT_PATTERN})?", tok.strip(".,;:()"), flags=re.I)
        if m and re.search(r"\d", m.group(1)):
            num = m.group(1).translate(LETTER_TO_DIGIT).strip(".")
            if re.fullmatch(r"\d+(?:\.\d+)?", num):
                strengths.append(re.sub(r"\.0+$", "", num))
                continue
        if re.fullmatch(UNIT_PATTERN, low):
            continue
        # word with stray digits -> letters ("Nap4" -> "Napa"); keep pure numbers out of the name
        if re.search(r"[a-z]", low) and re.search(r"\d", low):
            low = low.translate(DIGIT_TO_LETTER)
        name_tokens.append(low)
    name = _norm(" ".join(name_tokens))
    return ParsedLine(raw=raw, name=name, strengths=strengths, form=form)


# ---------------------------------------------------------------------------- matcher
class PrescriptionMatcher:
    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir = resolve_data_dir(data_dir)
        self.medicines_path = _data_file(self.data_dir, MEDICINES_ENV, "medicines_clean.csv")
        self.priors_path = _data_file(self.data_dir, PRIORS_ENV, "generic_priors.csv")
        self.ready = False
        self.load_error: str | None = None
        try:
            self._load()
            self.ready = True
        except Exception as exc:  # graceful fallback: matcher still answers, with 'unknown'
            self.load_error = f"{type(exc).__name__}: {exc}"

    # ------------------------------------------------------------------ data
    def _load(self) -> None:
        if pd is None:
            raise ImportError("pandas is required to load the medicine dataset")
        medicines_path = self.medicines_path
        priors_path = self.priors_path
        meds = pd.read_csv(medicines_path, keep_default_na=False)
        required = {"brand_name", "generic_name", "strength", "dosage_form", "manufacturer"}
        if not required.issubset(meds.columns):
            raise ValueError(f"medicines_clean.csv missing columns {required - set(meds.columns)}")
        if meds.empty:
            raise ValueError("medicines_clean.csv contains no rows")
        self.meds = meds
        # Priors are optional: a missing/empty/corrupt priors file degrades to a flat prior.
        self.log_prior: dict[str, float] = {}
        self.floor_log_prior = math.log(1.0 / (len(meds) + 1))
        try:
            priors = pd.read_csv(priors_path, keep_default_na=False)
            if {"generic_name", "log_prior"}.issubset(priors.columns) and not priors.empty:
                self.log_prior = dict(zip(priors.generic_name, priors.log_prior.astype(float)))
                self.floor_log_prior = float(priors.log_prior.min())
        except Exception:
            pass

        # candidate surface forms: brand names and generic names (doctors write either)
        self.products_by_key: dict[str, list[int]] = {}
        self.kind_by_key: dict[str, str] = {}
        self.display_by_key: dict[str, str] = {}
        for idx, (brand, generic) in enumerate(zip(meds.brand_name, meds.generic_name)):
            for kind, surface in (("brand", brand), ("generic", generic)):
                key = _norm(surface)
                if not key:
                    continue
                if key not in self.kind_by_key or kind == "brand":
                    self.kind_by_key[key] = kind
                self.products_by_key.setdefault(key, []).append(idx)
                self.display_by_key.setdefault(key, surface)
        self.keys = list(self.products_by_key)
        self.squashed = [_squash(k) for k in self.keys]
        self.phonetic = [_metaphone(k) for k in self.keys]
        self._numbers = [_numbers(s) for s in meds.strength]
        self._forms = [f.lower() for f in meds.dosage_form]
        # empirical dosage-form prior: tie-break between same-strength variants of one brand
        form_freq = meds.dosage_form.value_counts(normalize=True)
        self._form_logp = [math.log(form_freq[f]) for f in meds.dosage_form]

    # ------------------------------------------------------------------ similarity
    @staticmethod
    def string_similarity(q: str, cand: str, q_ph: str, c_ph: str) -> float:
        qs, cs = _squash(q), _squash(cand)
        if not qs or not cs:
            return 0.0
        lev = Levenshtein.normalized_similarity(qs, cs)
        # prefix: abbreviations like "azithro" for a longer name; compare against the first word too
        first = _squash(cand.split()[0]) if cand.split() else cs
        best_prefix = 0.0
        if len(qs) >= 4:
            for target in {cs, first}:
                head = target[: len(qs)]
                cover = min(1.0, len(qs) / max(len(target), 1))
                best_prefix = max(best_prefix, Levenshtein.normalized_similarity(qs, head) * (0.80 + 0.20 * cover))
        tok = fuzz.token_set_ratio(q, cand) / 100.0
        ph = Levenshtein.normalized_similarity(q_ph, c_ph) if q_ph and c_ph else 0.0
        edit = max(lev, best_prefix)
        return 0.50 * edit + 0.25 * tok + 0.25 * ph

    def _retrieve(self, name: str) -> set[int]:
        q_sq, q_ph = _squash(name), _metaphone(name)
        idx: set[int] = set()
        for choices, query, scorer in (
            (self.keys, name, fuzz.WRatio),
            (self.squashed, q_sq, fuzz.ratio),
            (self.squashed, q_sq, fuzz.partial_ratio),
            (self.phonetic, q_ph, fuzz.ratio),
        ):
            if not query:
                continue
            for _, _, i in process.extract(query, choices, scorer=scorer, limit=RETRIEVE_K):
                idx.add(i)
        return idx

    # ------------------------------------------------------------------ public API
    def match(self, text: str, top_k: int = 5) -> dict[str, Any]:
        # Never raise to the caller: coerce non-string input and clamp top_k.
        text = "" if text is None else str(text)
        try:
            top_k = max(1, min(int(top_k), 50))  # type: ignore[arg-type]
        except (TypeError, ValueError, OverflowError):
            top_k = 5
        parsed = parse_line(text)
        base = {"query": text, "parsed": {"name": parsed.name, "strengths": parsed.strengths, "form": parsed.form}}
        if not self.ready:
            return {**base, **self._unknown(f"matcher data unavailable ({self.load_error})")}
        if len(_squash(parsed.name)) < 2:
            return {**base, **self._unknown("no medicine name found in text")}

        variants = [(v, _metaphone(v), 1.0 if v == parsed.name else VARIANT_DISCOUNT) for v in _variants(parsed.name)]
        cand_idx: set[int] = set()
        for v, _, _ in variants:
            cand_idx |= self._retrieve(v)
        scored = []
        for i in cand_idx:
            key = self.keys[i]
            sim = max(w * self.string_similarity(v, key, ph, self.phonetic[i]) for v, ph, w in variants)
            if sim < MIN_SIMILARITY - 0.15:
                continue
            row, ctx_ll = self._best_product(self.products_by_key[key], parsed)
            generic = self.meds.generic_name.iat[row]
            lp = self.log_prior.get(generic, self.floor_log_prior)
            score = BETA * (sim - 1.0) + LAMBDA_PRIOR * lp + ctx_ll
            scored.append((score, sim, key, row, lp, ctx_ll))
        if not scored:
            return {**base, **self._unknown("no candidate above similarity floor")}

        scored.sort(key=lambda t: (-t[0], t[2]))
        # posterior over the retrieved candidates (softmax of log-scores)
        mx = scored[0][0]
        z = sum(math.exp(s[0] - mx) for s in scored)
        results = []
        for score, sim, key, row, lp, ctx in scored[:top_k]:
            r = self.meds.iloc[row]
            on_generic = self.kind_by_key[key] == "generic"
            results.append({
                "brand_name": None if on_generic else r.brand_name,
                "example_brand": r.brand_name,
                "generic_name": r.generic_name, "strength": r.strength,
                "dosage_form": r.dosage_form, "manufacturer": r.manufacturer,
                "matched_on": self.kind_by_key[key], "matched_text": self.display_by_key[key],
                "confidence": round(math.exp(score - mx) / z, 4),
                "string_similarity": round(sim, 4), "log_prior": round(lp, 4),
                "context_loglik": round(ctx, 2), "score": round(score, 4),
            })
        best = results[0]
        status = "matched" if best["string_similarity"] >= MIN_SIMILARITY else "unknown"
        if status == "unknown":
            return {**base, **self._unknown("best candidate below similarity threshold"), "alternatives": results}
        return {**base, "status": status, "match": best, "alternatives": results[1:]}

    def match_many(self, lines: list[str], top_k: int = 5) -> list[dict[str, Any]]:
        return [self.match(line, top_k=top_k) for line in lines]

    # ------------------------------------------------------------------ internals
    def _best_product(self, rows: list[int], parsed: ParsedLine) -> tuple[int, float]:
        """Choose the product row of a candidate that best fits the parsed strength/form, plus its log-likelihood."""
        want = set(parsed.strengths)
        best_row, best_ll, best_tie = rows[0], 0.0, -math.inf
        for r in rows:
            ll = 0.0
            if want:
                ll += STRENGTH_HIT if want & self._numbers[r] else STRENGTH_MISS
            if parsed.form:
                ll += FORM_HIT if parsed.form in self._forms[r] else FORM_MISS
            # tie-break toward the more common generic for brands that span several
            exact = 0.1 if want and want == set(self._numbers[r]) else 0.0
            ll_tie = (ll + exact + 1e-2 * self._form_logp[r]
                      + 1e-3 * self.log_prior.get(self.meds.generic_name.iat[r], self.floor_log_prior))
            if ll_tie > best_tie:
                best_row, best_ll, best_tie = r, ll, ll_tie
        return best_row, round(best_ll, 6)

    @staticmethod
    def _unknown(reason: str) -> dict[str, Any]:
        return {"status": "unknown", "reason": reason,
                "match": {"brand_name": "unknown", "generic_name": "unknown", "strength": "unknown",
                          "dosage_form": "unknown", "manufacturer": "unknown", "confidence": 0.0},
                "alternatives": []}


_default: PrescriptionMatcher | None = None
_default_lock = threading.Lock()


def _singleton_key(data_dir: str | Path | None) -> tuple[Path, Path, Path]:
    resolved = resolve_data_dir(data_dir)
    return (resolved, _data_file(resolved, MEDICINES_ENV, "medicines_clean.csv"),
            _data_file(resolved, PRIORS_ENV, "generic_priors.csv"))


def get_matcher(data_dir: str | Path | None = None) -> PrescriptionMatcher:
    """Process-wide singleton (loads ~22k rows once, ~1 s).

    Reloads when the data directory OR either per-file env override changes,
    so a long-lived process never serves a stale dataset after reconfiguration.
    """
    global _default
    key = _singleton_key(data_dir)
    with _default_lock:
        if _default is None or key != (_default.data_dir, _default.medicines_path, _default.priors_path):
            _default = PrescriptionMatcher(key[0])
        return _default


def match(text: str, top_k: int = 5) -> dict[str, Any]:
    return get_matcher().match(text, top_k=top_k)


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        sys.exit('usage: python -m ml_engine.prescription_matcher "<prescription line>" [...]')
    for line in sys.argv[1:]:
        print(json.dumps(match(line, top_k=3), indent=2))
