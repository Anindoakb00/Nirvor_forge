"""Trie (prefix tree) autocomplete over medicine brand/generic names.

CPU-only, stdlib-only. Build lazily from ``medicines_clean.csv`` via
``build_from_csv``; constructing a ``MedicineTrie`` never touches the disk.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any


class _TrieNode:
    __slots__ = ("children", "terminal_names")

    def __init__(self) -> None:
        self.children: dict[str, _TrieNode] = {}
        self.terminal_names: set[str] = set()


class MedicineTrie:
    def __init__(self) -> None:
        self._root = _TrieNode()
        self._names: set[str] = set()

    @staticmethod
    def _key(name: Any) -> str:
        return name.strip().lower() if isinstance(name, str) else ""

    def insert(self, name: Any) -> bool:
        key = self._key(name)
        if not key:
            return False
        display = " ".join(str(name).strip().split())
        node = self._root
        for char in key:
            node = node.children.setdefault(char, _TrieNode())
        node.terminal_names.add(display)
        self._names.add(display)
        return True

    def search_prefix(self, prefix: Any, limit: int = 10) -> list[str]:
        """Display names starting with ``prefix`` (case-insensitive)."""
        key = self._key(prefix)
        if not key:
            return []
        try:
            cap = max(int(limit), 0)
        except (TypeError, ValueError):
            cap = 10
        if cap == 0:
            return []
        node = self._root
        for char in key:
            nxt = node.children.get(char)
            if nxt is None:
                return []
            node = nxt
        found: list[str] = []
        stack = [node]
        while stack:
            current = stack.pop()
            found.extend(current.terminal_names)
            stack.extend(current.children.values())
        return sorted(found, key=str.lower)[:cap]

    # Familiar alias for autocomplete callers.
    autocomplete = search_prefix

    def build_from_csv(self, csv_path: str | Path) -> int:
        """Insert brand/generic names from medicines_clean.csv; returns rows read."""
        path = Path(csv_path)
        if not path.exists():
            return 0
        rows = 0
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                rows += 1
                self.insert(row.get("brand_name"))
                self.insert(row.get("generic_name"))
        return rows

    @property
    def size(self) -> int:
        return len(self._names)


def default_csv_path() -> Path:
    """Locate medicines_clean.csv next to this package (vendored or sibling)."""
    root = Path(__file__).resolve().parents[1]
    candidates = [
        root / "src" / "ml" / "data" / "medicines_clean.csv",
        root.parent / "Nirvor_forge" / "src" / "ml" / "data" / "medicines_clean.csv",
    ]
    return next((c for c in candidates if c.exists()), candidates[0])


_DEFAULT_TRIE: MedicineTrie | None = None


def get_default_trie() -> MedicineTrie:
    global _DEFAULT_TRIE
    if _DEFAULT_TRIE is None:
        trie = MedicineTrie()
        trie.build_from_csv(default_csv_path())
        _DEFAULT_TRIE = trie
    return _DEFAULT_TRIE


def autocomplete(prefix: str, limit: int = 10) -> list[str]:
    return get_default_trie().search_prefix(prefix, limit=limit)


def default_trie_size() -> int:
    """Names in the default trie, or 0 if it has not been built yet (no I/O)."""
    return _DEFAULT_TRIE.size if _DEFAULT_TRIE is not None else 0
