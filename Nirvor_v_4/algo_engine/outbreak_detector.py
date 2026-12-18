"""Outbreak detector: deque sliding window + Counter + heapq, CPU-only.

Events live in a ``collections.deque`` pruned to a retention window on every
insert. ``get_top_signals`` compares the current window's per-code counts
against the immediately preceding window of equal length (the baseline) and
returns the top-K codes by spike ratio via ``heapq.nlargest``.
"""
from __future__ import annotations

import heapq
import time
from collections import Counter, deque
from typing import Any

_RETENTION_SECONDS = 7 * 24 * 3600  # keep at most a week of events in memory


class OutbreakDetector:
    def __init__(self, retention_seconds: int = _RETENTION_SECONDS) -> None:
        self._events: deque[tuple[float, str, str]] = deque()
        self._retention = retention_seconds
        self._latest_ts: float | None = None

    @staticmethod
    def _normalize_code(icd10_code: Any) -> str:
        return icd10_code.strip().upper() if isinstance(icd10_code, str) else ""

    def record_case(self, icd10_code: str, timestamp: float,
                    region: str = "default") -> bool:
        """Append one case; returns False (never raises) for bad input."""
        code = self._normalize_code(icd10_code)
        if not code:
            return False
        try:
            ts = float(timestamp)
        except (TypeError, ValueError):
            ts = time.time()
        region_name = region.strip() if isinstance(region, str) and region.strip() else "default"
        self._events.append((ts, code, region_name))
        self._latest_ts = ts if self._latest_ts is None else max(self._latest_ts, ts)
        cutoff = self._latest_ts - self._retention
        while self._events and self._events[0][0] < cutoff:
            self._events.popleft()
        return True

    def get_top_signals(self, top_k: int = 5, window_hours: int = 24) -> list[dict[str, Any]]:
        """Top-K rising ICD-10 codes in the window vs. the previous window."""
        if not self._events or self._latest_ts is None:
            return []
        try:
            k = max(int(top_k), 0)
        except (TypeError, ValueError):
            k = 5
        try:
            window = max(float(window_hours), 0.0) * 3600
        except (TypeError, ValueError):
            window = 24 * 3600.0
        if k == 0 or window <= 0:
            return []
        now = self._latest_ts
        window_start = now - window
        current: Counter[str] = Counter()
        baseline: Counter[str] = Counter()
        regions: dict[str, set[str]] = {}
        for ts, code, region in self._events:
            if ts >= window_start:
                current[code] += 1
                regions.setdefault(code, set()).add(region)
            elif ts >= window_start - window:
                baseline[code] += 1
        signals = []
        for code, count in current.items():
            base = baseline.get(code, 0)
            ratio = float(count) if base == 0 else round(count / base, 3)
            signals.append({
                "icd10_code": code, "count": count, "baseline_count": base,
                "spike_ratio": ratio, "window_hours": int(window / 3600),
                "regions": sorted(regions.get(code, set())),
                "rising": ratio >= 1.5 and count >= 2,
            })
        return heapq.nlargest(k, signals,
                              key=lambda s: (s["spike_ratio"], s["count"], s["icd10_code"]))

    def clear(self) -> None:
        self._events.clear()
        self._latest_ts = None

    def stats(self) -> dict[str, int]:
        return {"events_in_memory": len(self._events)}


DEFAULT_DETECTOR = OutbreakDetector()


def record_case(icd10_code: str, timestamp: float, region: str = "default") -> bool:
    return DEFAULT_DETECTOR.record_case(icd10_code, timestamp, region)


def get_top_signals(top_k: int = 5, window_hours: int = 24) -> list[dict[str, Any]]:
    return DEFAULT_DETECTOR.get_top_signals(top_k=top_k, window_hours=window_hours)


def reset_detector() -> None:
    DEFAULT_DETECTOR.clear()
