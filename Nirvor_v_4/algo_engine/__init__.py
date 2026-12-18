"""Nirvor DSA algo engine: CPU-only, zero external APIs, stdlib algorithms.

Self-contained package (graph BFS/Dijkstra, sliding-window outbreak signals,
trie autocomplete). It never imports the ML engine in ``src/ml`` and never
modifies the existing ``/api/forge/*`` routes.
"""
from .interaction_graph import (
    DEFAULT_GRAPH,
    InteractionGraph,
    check_interactions,
    find_interaction_path,
)
from .outbreak_detector import (
    DEFAULT_DETECTOR,
    OutbreakDetector,
    get_top_signals,
    record_case,
)
from .routing_solver import (
    DEFAULT_ROUTER,
    ReferralRouter,
    compute_referral_route,
    rank_triage_queue,
)
from .trie_index import MedicineTrie, autocomplete

__all__ = [
    "DEFAULT_DETECTOR",
    "DEFAULT_GRAPH",
    "DEFAULT_ROUTER",
    "InteractionGraph",
    "MedicineTrie",
    "OutbreakDetector",
    "ReferralRouter",
    "autocomplete",
    "check_interactions",
    "compute_referral_route",
    "find_interaction_path",
    "get_top_signals",
    "rank_triage_queue",
    "record_case",
]
