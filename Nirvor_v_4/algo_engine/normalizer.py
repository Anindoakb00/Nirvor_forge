"""Ingredient normaliser: generic-name strings -> canonical ingredient keys.

The ML matcher returns generic names exactly as the medicine dataset spells them,
e.g. ``"Warfarin Sodium"``, ``"Clopidogrel + Aspirin"``,
``"Naproxen Sodium + Esomeprazole Magnesium"`` or ``"Diclofenac Sodium (Ophthalmic)"``.
The normaliser splits combinations and removes salt/hydrate words and markers,
so every such string lands on the same ingredient keys the reference CSVs use.

All vocabulary is data: ``salt_tokens.csv``, ``route_markers.csv`` and
``ingredient_aliases.csv``. This module contains no drug names.

Rules (all mechanical, no clinical judgement):
    1. Square-bracket notes are dropped: ``"Calcium Carbonate [Coral source]"``.
    2. Parenthetical text is removed. When it matches a row in
       ``route_markers.csv`` the route is recorded (reported only, never used to
       hide an interaction).
    3. The rest is split on ``+`` into components.
    4. In each component, salt/hydrate tokens are removed, but only if a non-salt
       word remains. ``"Potassium Chloride"`` therefore stays whole.
    5. Aliases are applied last.

Complexity: O(L) per generic string of length L (token-set lookups are O(1)).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .data_loader import TableStatus, load_table

_BRACKETS = re.compile(r"\[[^\]]*\]")
_PARENS = re.compile(r"\(([^)]*)\)")
_WORD = re.compile(r"[a-z0-9][a-z0-9\-']*")


@dataclass
class NormalizedGeneric:
    input: str
    ingredients: list[str] = field(default_factory=list)
    routes: list[str] = field(default_factory=list)
    stripped_tokens: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"input": self.input, "ingredients": self.ingredients,
                "routes": self.routes, "stripped_tokens": self.stripped_tokens}


class IngredientNormalizer:
    def __init__(self, salt_tokens: set[str] | None = None,
                 route_markers: dict[str, str] | None = None,
                 aliases: dict[str, str] | None = None) -> None:
        self.salt_tokens = {t.lower() for t in (salt_tokens or set())}
        self.route_markers = {k.lower(): v for k, v in (route_markers or {}).items()}
        self.aliases = {k.lower(): v.lower() for k, v in (aliases or {}).items()}
        self.status: list[TableStatus] = []

    @classmethod
    def from_csv(cls, directory: Path | None = None) -> IngredientNormalizer:
        salts, s1 = load_table("salt_tokens", directory)
        markers, s2 = load_table("route_markers", directory)
        aliases, s3 = load_table("ingredient_aliases", directory)
        norm = cls({r["token"] for r in salts},
                   {r["marker"]: r["route"] for r in markers},
                   {r["alias"]: r["canonical"] for r in aliases})
        norm.status = [s1, s2, s3]
        return norm

    def _component_key(self, text: str, stripped: list[str]) -> str:
        words = _WORD.findall(text.lower())
        if not words:
            return ""
        kept = [w for w in words if w not in self.salt_tokens]
        if kept and len(kept) < len(words):
            stripped.extend(w for w in words if w in self.salt_tokens)
            words = kept
        key = " ".join(words)
        return self.aliases.get(key, key)

    def normalize(self, generic: Any) -> NormalizedGeneric:
        """Split and clean one generic-name string. Non-strings give no ingredients."""
        raw = generic if isinstance(generic, str) else ""
        result = NormalizedGeneric(input=" ".join(raw.split()))
        if not raw.strip():
            return result
        text = _BRACKETS.sub(" ", raw)
        for marker in _PARENS.findall(text):
            route = self.route_markers.get(" ".join(marker.lower().split()))
            if route and route not in result.routes:
                result.routes.append(route)
        text = _PARENS.sub(" ", text)
        for part in text.split("+"):
            key = self._component_key(part, result.stripped_tokens)
            if key and key not in result.ingredients:
                result.ingredients.append(key)
        return result

    def ingredient_key(self, name: Any) -> str:
        """Single canonical key for one drug name (first ingredient), or ''."""
        found = self.normalize(name).ingredients
        return found[0] if found else ""


_DEFAULT: IngredientNormalizer | None = None


def get_normalizer() -> IngredientNormalizer:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = IngredientNormalizer.from_csv()
    return _DEFAULT


def normalize_generic_name(generic: Any) -> dict[str, Any]:
    return get_normalizer().normalize(generic).as_dict()
