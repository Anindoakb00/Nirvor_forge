"""Nirvor_v_4 — Module 2: symptom / triage-note → ICD-10 matcher.

Maps free text such as "burning urination and lower abdominal pain" to ranked ICD-10-CM codes using
data/icd10_clean.csv (icd10_code, description, symptom_terms, specialty).

How a query is scored
---------------------
1. Every CSV row is a document: official description + one real symptom description for that code.
2. Row similarity = blend of
     • cosine similarity on word TF-IDF   (1–2-grams, English stop words removed)
     • cosine similarity on char_wb TF-IDF (3–5-grams: robust to typos and word forms)
     • RapidFuzz token-set similarity     (content words only)
3. Code score ("similarity") = mean of that code's best TOP_M row similarities (a small k-NN vote).
4. Confidence = softmax(code score / TEMPERATURE) over all codes, so confidences sum to 1.
5. Clinical jargon and lay variants are bridged by data/symptom_synonyms.csv (e.g. a medical term is
   expanded with its everyday phrase) — applied identically to the indexed rows and to the query.
6. If the text has no known clinical words, is mostly off-topic, or the best similarity is below
   MIN_SIMILARITY, the answer is status "unknown" — the matcher never forces a diagnosis.

Design constraints: CPU-only, < 50 ms per query, never raises on bad input or missing data,
and ZERO hardcoded ICD-10 codes, disease names or symptom rules — everything comes from the CSV.
Tunables below were chosen by 5-fold cross-validation on the training rows (scripts/tune_icd10.py).
"""
from __future__ import annotations

import math
import os
import re
import threading
import unicodedata
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

try:  # hard numeric deps; a missing wheel must degrade to "unknown", never break import
    import numpy as np
except ImportError:  # pragma: no cover
    np = None  # type: ignore[assignment]
try:
    import pandas as pd
except ImportError:  # pragma: no cover
    pd = None  # type: ignore[assignment]
try:
    from rapidfuzz import fuzz, process
except ImportError:  # pragma: no cover
    fuzz = None  # type: ignore[assignment]
    process = None  # type: ignore[assignment]
try:
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
except ImportError:  # pragma: no cover
    ENGLISH_STOP_WORDS = frozenset()  # type: ignore[assignment]
    TfidfVectorizer = None  # type: ignore[assignment]

_DEPS_ERROR: str | None = None
if np is None or pd is None or TfidfVectorizer is None or fuzz is None or process is None:
    _DEPS_ERROR = "ImportError: icd10 matcher requires numpy/pandas/rapidfuzz/scikit-learn"

try:  # Snowball (Porter2) stemmer: aggressive, urination / urinate / urine -> "urin"
    import snowballstemmer

    _SNOWBALL = snowballstemmer.stemmer("english").stemWord
except ImportError:  # pragma: no cover
    _SNOWBALL = None


def light_stem(w: str) -> str:
    """Inflection-only stemmer: burning/burns -> burn, joints -> joint; keeps urine != urination."""
    if len(w) > 5 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 4 and w.endswith("ed"):
        w = w[:-2]
    if len(w) > 4 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    return w


DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DATA_DIR_ENV = "NIRVOR_DATA_DIR"
CLEAN_ENV = "NIRVOR_ICD10_CLEAN_CSV"
SYNONYMS_ENV = "NIRVOR_SYMPTOM_SYNONYMS_CSV"
REQUIRED_COLUMNS = ("icd10_code", "description", "symptom_terms", "specialty")


def resolve_data_dir(data_dir: str | Path | None = None) -> Path:
    """Directory precedence: explicit argument, then $NIRVOR_DATA_DIR, then package data/."""
    if data_dir is not None:
        return Path(data_dir).expanduser().resolve()
    override = os.environ.get(DATA_DIR_ENV, "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return DEFAULT_DATA_DIR


def _data_file(data_dir: Path, env_name: str, filename: str) -> Path:
    override = os.environ.get(env_name, "").strip()
    return Path(override).expanduser().resolve() if override else data_dir / filename


@dataclass(frozen=True)
class Params:
    w_word: float = 0.45         # weight of word TF-IDF cosine
    w_char: float = 0.45         # weight of char_wb TF-IDF cosine
    w_fuzz: float = 0.1          # weight of RapidFuzz token-set similarity
    top_m: int = 3               # rows per code averaged into the code score
    temperature: float = 0.02    # softmax temperature (calibrated by NLL on CV folds)
    min_similarity: float = 0.20 # below this → "unknown"
    min_term_coverage: float = 0.5  # share of the query's content words the dataset vocabulary must know ...
    min_known_terms: int = 3        # ... unless at least this many distinct known terms are present
    stemmer: str = "light"          # "light" (inflections only) or "snowball" (Porter2); chosen by CV


DEFAULT_PARAMS = Params()
_TOKEN = re.compile(r"[a-z][a-z]+")


def normalize(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def content_words(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text) if t not in ENGLISH_STOP_WORDS]


@lru_cache(maxsize=100_000)
def _stem_with(kind: str, word: str) -> str:
    if kind == "snowball" and _SNOWBALL is not None:
        return _SNOWBALL(word)
    return light_stem(word)


class ICD10Matcher:
    def __init__(self, data_dir: str | Path | None = None, params: Params = DEFAULT_PARAMS,
                 frame: Any | None = None):
        self.data_dir = resolve_data_dir(data_dir)
        self.clean_path = _data_file(self.data_dir, CLEAN_ENV, "icd10_clean.csv")
        self.synonyms_path = _data_file(self.data_dir, SYNONYMS_ENV, "symptom_synonyms.csv")
        self.params = params
        self.ready = False
        self.load_error: str | None = _DEPS_ERROR
        try:
            if _DEPS_ERROR is not None:
                raise ImportError(_DEPS_ERROR)
            self._load_synonyms(self.synonyms_path)
            df = frame if frame is not None else pd.read_csv(
                self.clean_path, dtype=str, keep_default_na=False)
            self._build(df)
            self.ready = True
            self.load_error = None
        except Exception as exc:  # graceful fallback: still answers, with "unknown"
            if self.load_error is None:
                self.load_error = f"{type(exc).__name__}: {exc}"

    def stem(self, word: str) -> str:
        return _stem_with(self.params.stemmer, word)

    def stem_tokens(self, text: str) -> list[str]:
        """Tokenizer for the word TF-IDF: normalise, drop stop words, stem."""
        return [self.stem(t) for t in content_words(normalize(text))]

    # ------------------------------------------------------------------ vocabulary bridge
    def _load_synonyms(self, path: Path) -> None:
        """Optional data/symptom_synonyms.csv (term -> canonical lay phrase). Missing file = no expansion."""
        self._syn_map: dict[str, str] = {}
        self._syn_re = None
        if not path.exists():
            return
        syn = pd.read_csv(path, dtype=str, keep_default_na=False)
        for term, canon in zip(syn["term"], syn["canonical"]):
            term, canon = normalize(term), normalize(canon)
            if term and canon:
                self._syn_map[term] = canon
        if self._syn_map:
            alts = "|".join(re.escape(t) for t in sorted(self._syn_map, key=len, reverse=True))
            self._syn_re = re.compile(rf"(?<![a-z])({alts})(?![a-z])")

    def expand(self, text: str) -> tuple[str, set[str]]:
        """Normalise and append canonical phrases for any synonym found; returns (text, words covered)."""
        q = normalize(text)
        if self._syn_re is None:
            return q, set()
        hits = [m.group(1) for m in self._syn_re.finditer(q)]
        if not hits:
            return q, set()
        covered = {w for h in hits for w in _TOKEN.findall(h)}
        return q + " ; " + " ".join(dict.fromkeys(self._syn_map[h] for h in hits)), covered

    # ------------------------------------------------------------------ index
    def _build(self, df: pd.DataFrame) -> None:
        missing = set(REQUIRED_COLUMNS) - set(df.columns)
        if missing:
            raise ValueError(f"icd10_clean.csv missing columns {sorted(missing)}")
        df = df[list(REQUIRED_COLUMNS)].astype(str)
        df = df[(df.icd10_code.str.strip() != "") & (df.symptom_terms.str.strip() != "")].reset_index(drop=True)
        if df.empty:
            raise ValueError("icd10_clean.csv has no usable rows")

        self.codes = sorted(df.icd10_code.unique())
        code_index = {c: i for i, c in enumerate(self.codes)}
        self.row_code = df.icd10_code.map(code_index).to_numpy()
        meta = df.drop_duplicates("icd10_code").set_index("icd10_code")
        self.description = meta.description.to_dict()
        self.specialty = meta.specialty.to_dict()

        docs = [self.expand(f"{d}. {s}")[0] for d, s in zip(df.description, df.symptom_terms)]
        self.word_vec = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), tokenizer=self.stem_tokens,
                                        token_pattern=None, lowercase=False, sublinear_tf=True)
        self.char_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2)
        self.Xw = self.word_vec.fit_transform(docs)
        self.Xc = self.char_vec.fit_transform(docs)
        self.vocab = {t for t in self.word_vec.vocabulary_ if " " not in t}
        self.fuzz_docs = [" ".join(self.stem_tokens(d)) for d in docs]
        self.code_terms = [set() for _ in self.codes]
        for words, ci in zip(self.fuzz_docs, self.row_code):
            self.code_terms[ci].update(words.split())
        # rows grouped by code, for the top-m vote
        order = np.argsort(self.row_code, kind="stable")
        bounds = np.searchsorted(self.row_code[order], np.arange(len(self.codes) + 1))
        self._groups = [order[bounds[i]:bounds[i + 1]] for i in range(len(self.codes))]

    # ------------------------------------------------------------------ scoring
    def score_codes(self, text: str) -> tuple[np.ndarray, list[str]]:
        """Return (code similarity array aligned with self.codes, known query terms)."""
        p = self.params
        q, covered = self.expand(text)
        self._covered_last = covered
        words = content_words(normalize(text))
        terms = [w for w in words if self.stem(w) in self.vocab or w in covered]
        sims = np.zeros(len(self.codes))
        self._last_coverage = len(terms) / len(words) if words else 0.0
        self._last_known = len(set(terms))
        if not terms:
            return sims, terms
        words = content_words(q)
        row = p.w_word * (self.Xw @ self.word_vec.transform([q]).T).toarray().ravel()
        row += p.w_char * (self.Xc @ self.char_vec.transform([q]).T).toarray().ravel()
        if p.w_fuzz:
            row += p.w_fuzz * process.cdist([" ".join(self.stem(w) for w in words)], self.fuzz_docs,
                                            scorer=fuzz.token_set_ratio, dtype=np.float32)[0] / 100.0
        for i, idx in enumerate(self._groups):
            vals = row[idx]
            m = min(p.top_m, len(vals))
            sims[i] = np.partition(vals, len(vals) - m)[-m:].mean()
        return sims, terms

    def probabilities(self, sims: np.ndarray) -> np.ndarray:
        z = sims / self.params.temperature
        z = np.exp(z - z.max())
        return z / z.sum()

    # ------------------------------------------------------------------ public API
    def match(self, text: str, top_k: int = 5) -> dict[str, Any]:
        query = "" if text is None else str(text)
        if not self.ready:
            return self._unknown(query, f"matcher data unavailable ({self.load_error})")
        if not re.search(r"[A-Za-z]{2,}", query):
            return self._unknown(query, "no symptom text provided")
        sims, terms = self.score_codes(query)
        if not terms:
            return self._unknown(query, "no recognised clinical terms in text")
        if self._last_coverage < self.params.min_term_coverage and self._last_known < self.params.min_known_terms:
            return self._unknown(query, "text is mostly not about symptoms")
        probs = self.probabilities(sims)
        order = np.argsort(-probs, kind="stable")[: max(1, int(top_k))]
        results = [self._entry(i, probs[i], sims[i], terms) for i in order]
        if results[0]["similarity"] < self.params.min_similarity:
            out = self._unknown(query, "best match below similarity threshold")
            out["alternatives"] = results
            return out
        return {"query": query, "status": "matched", "match": results[0], "alternatives": results[1:]}

    def _entry(self, i: int, prob: float, sim: float, terms: list[str]) -> dict[str, Any]:
        code = self.codes[i]
        return {"icd10_code": code, "description": self.description[code], "specialty": self.specialty[code],
                "confidence": round(float(prob), 4), "similarity": round(float(sim), 4),
                "matched_terms": [t for t in dict.fromkeys(terms)
                                  if self.stem(t) in self.code_terms[i] or t in self._covered_last][:8]}

    @staticmethod
    def _unknown(query: str, reason: str) -> dict[str, Any]:
        return {"query": query, "status": "unknown", "reason": reason,
                "match": {"icd10_code": "unknown", "description": "unknown", "specialty": "unknown",
                          "confidence": 0.0, "similarity": 0.0},
                "alternatives": []}


_default: ICD10Matcher | None = None
_default_lock = threading.Lock()


def _singleton_key(data_dir: str | Path | None) -> tuple[Path, Path, Path]:
    resolved = resolve_data_dir(data_dir)
    return (resolved, _data_file(resolved, CLEAN_ENV, "icd10_clean.csv"),
            _data_file(resolved, SYNONYMS_ENV, "symptom_synonyms.csv"))


def get_icd10_matcher(data_dir: str | Path | None = None) -> ICD10Matcher:
    """Process-wide singleton (loads the 22-code index once).

    Reloads when the data directory or either per-file env override changes,
    so a long-lived process never serves a stale dataset after reconfiguration.
    """
    global _default
    key = _singleton_key(data_dir)
    with _default_lock:
        if _default is None or key != (_default.data_dir, _default.clean_path, _default.synonyms_path):
            _default = ICD10Matcher(key[0])
        return _default


def match_symptoms(text: str, top_k: int = 5) -> dict[str, Any]:
    return get_icd10_matcher().match(text, top_k=top_k)


def with_params(base: Params = DEFAULT_PARAMS, **changes) -> Params:
    return replace(base, **changes)


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        sys.exit('usage: python -m ml_engine.icd10_matcher "<symptoms or triage note>" [...]')
    for line in sys.argv[1:]:
        print(json.dumps(match_symptoms(line, top_k=3), indent=2))
