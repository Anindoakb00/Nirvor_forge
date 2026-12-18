"""Outbreak detector: deque sliding window + Counter + heapq, CPU-only.

Events live in a ``collections.deque`` pruned to a retention window on every
insert. ``get_top_signals`` counts each code in the current window and compares
it with a baseline: the mean count over the ``baseline_windows`` windows of equal
length just before it.

Spike statistics per code:
    spike_ratio  count / baseline mean (or count when the baseline is 0)
    expected     lambda = max(baseline mean, ``min_expected``). The floor keeps a
                 code never seen before from scoring as infinitely surprising.
    p_value      Poisson upper tail P(X >= count | lambda)
    spike_score  -log10(p_value), capped at 12. Higher means more surprising.
    significant  p_value < alpha (default 0.05)
    rising       ratio >= 1.5 and count >= 2 (the original rule, kept)

Serverless hosts such as Vercel keep no memory between requests, so
``detect_signals`` is stateless: the caller sends the history with each request,
and a fresh detector is built per call.

Complexity: insert O(1) amortised; get_top_signals O(N + U log K) for N events in
memory and U distinct codes; the Poisson tail is O(count) per code.
"""
from __future__ import annotations

import heapq
import math
import time
from collections import Counter, deque
from typing import Any

_RETENTION_SECONDS = 7 * 24 * 3600  # keep at most a week of events in memory
_MIN_EXPECTED = 0.5
_ALPHA = 0.05
_SCORE_CAP = 12.0


def poisson_upper_tail(count: int, lam: float) -> float:
    """P(X >= count) for X ~ Poisson(lam), via a log-space sum of the lower tail."""
    if count <= 0:
        return 1.0
    if lam <= 0:
        return 0.0
    log_term = -lam  # log P(X = 0)
    lower = math.exp(log_term)
    for i in range(1, count):
        log_term += math.log(lam) - math.log(i)
        lower += math.exp(log_term)
    return max(0.0, min(1.0, 1.0 - lower))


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
            if not math.isfinite(ts):
                raise ValueError
        except (TypeError, ValueError):
            ts = time.time()
        region_name = region.strip() if isinstance(region, str) and region.strip() else "default"
        self._events.append((ts, code, region_name))
        self._latest_ts = ts if self._latest_ts is None else max(self._latest_ts, ts)
        cutoff = self._latest_ts - self._retention
        while self._events and self._events[0][0] < cutoff:
            self._events.popleft()
        return True

    def get_top_signals(self, top_k: int = 5, window_hours: float = 24,
                        baseline_windows: int = 1, now: float | None = None,
                        min_expected: float = _MIN_EXPECTED,
                        alpha: float = _ALPHA) -> list[dict[str, Any]]:
        """Top-K codes in the window, ranked by spike score then ratio then count."""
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
        try:
            windows = min(max(int(baseline_windows), 1), 52)
        except (TypeError, ValueError):
            windows = 1
        if k == 0 or window <= 0:
            return []
        try:
            end = float(now) if now is not None else self._latest_ts
        except (TypeError, ValueError):
            end = self._latest_ts
        window_start = end - window
        baseline_start = window_start - window * windows
        current: Counter[str] = Counter()
        baseline: Counter[str] = Counter()
        regions: dict[str, set[str]] = {}
        for ts, code, region in self._events:
            if window_start <= ts <= end:
                current[code] += 1
                regions.setdefault(code, set()).add(region)
            elif baseline_start <= ts < window_start:
                baseline[code] += 1
        signals = []
        for code, count in current.items():
            base_mean = baseline.get(code, 0) / windows
            ratio = float(count) if base_mean == 0 else round(count / base_mean, 3)
            expected = max(base_mean, min_expected)
            p_value = poisson_upper_tail(count, expected)
            score = _SCORE_CAP if p_value <= 0 else min(_SCORE_CAP, -math.log10(p_value))
            signals.append({
                "icd10_code": code, "count": count,
                "baseline_count": round(base_mean, 3),
                "baseline_windows": windows,
                "spike_ratio": ratio, "window_hours": round(window / 3600, 3),
                "expected": round(expected, 3),
                "p_value": float(f"{p_value:.6g}"),
                "spike_score": round(score, 3),
                "significant": p_value < alpha,
                "regions": sorted(regions.get(code, set())),
                "rising": ratio >= 1.5 and count >= 2,
            })
        return heapq.nlargest(k, signals, key=lambda s: (
            s["spike_score"], s["spike_ratio"], s["count"], s["icd10_code"]))

    def clear(self) -> None:
        self._events.clear()
        self._latest_ts = None

    def stats(self) -> dict[str, int]:
        return {"events_in_memory": len(self._events)}


def detect_signals(cases: Any, top_k: int = 5, window_hours: float = 24,
                   baseline_windows: int = 1, now: float | None = None,
                   retention_seconds: int | None = None) -> dict[str, Any]:
    """Stateless detection over caller-supplied history (no server memory)."""
    windows = baseline_windows if isinstance(baseline_windows, int) else 1
    try:
        span = float(window_hours) * 3600 * (max(windows, 1) + 1)
    except (TypeError, ValueError):
        span = _RETENTION_SECONDS
    detector = OutbreakDetector(retention_seconds or max(int(span) + 1, 1))
    recorded = rejected = 0
    events = sorted(
        (c for c in (cases if isinstance(cases, list) else []) if isinstance(c, dict)),
        key=lambda c: c.get("timestamp") if isinstance(c.get("timestamp"), (int, float)) else 0)
    for case in events:
        if detector.record_case(case.get("icd10_code", ""),
                                case.get("timestamp", time.time()),
                                case.get("region", "default")):
            recorded += 1
        else:
            rejected += 1
    signals = detector.get_top_signals(top_k=top_k, window_hours=window_hours,
                                       baseline_windows=baseline_windows, now=now)
    return {"recorded": recorded, "rejected": rejected, "signals": signals,
            "count": len(signals), "mode": "stateless"}


DEFAULT_DETECTOR = OutbreakDetector()


def record_case(icd10_code: str, timestamp: float, region: str = "default") -> bool:
    return DEFAULT_DETECTOR.record_case(icd10_code, timestamp, region)


def get_top_signals(top_k: int = 5, window_hours: int = 24) -> list[dict[str, Any]]:
    return DEFAULT_DETECTOR.get_top_signals(top_k=top_k, window_hours=window_hours)


def reset_detector() -> None:
    DEFAULT_DETECTOR.clear()
