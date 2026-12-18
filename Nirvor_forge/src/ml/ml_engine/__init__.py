"""Nirvor ML engine package.

Lazy re-exports keep ``import ml_engine`` cheap and safe even when pandas
(the matcher's only hard dependency) is not installed.
"""
from __future__ import annotations

__all__ = ["PrescriptionMatcher", "get_matcher", "handle_triage_request"]


def __getattr__(name: str):
    if name in ("PrescriptionMatcher", "get_matcher"):
        from .prescription_matcher import PrescriptionMatcher, get_matcher

        return {"PrescriptionMatcher": PrescriptionMatcher, "get_matcher": get_matcher}[name]
    if name == "handle_triage_request":
        from .triage_handler import handle_triage_request

        return handle_triage_request
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
