"""Nirvor DSA algo engine: CPU-only, zero external APIs, stdlib algorithms.

Self-contained package (graph BFS/Dijkstra, sliding-window outbreak signals,
trie autocomplete, ingredient normaliser). All domain data is loaded from
``algo_engine/data/*.csv``. It never imports the ML engine in ``src/ml`` and never
modifies the existing ``/api/forge/*`` routes.
"""
from .assess import assess
from .data_loader import data_report
from .interaction_graph import (
    DEFAULT_GRAPH,
    InteractionGraph,
    check_interactions,
    find_interaction_path,
)
from .outbreak_detector import (
    DEFAULT_DETECTOR,
    OutbreakDetector,
    detect_signals,
    get_top_signals,
    poisson_upper_tail,
    record_case,
)
from .routing_solver import (
    DEFAULT_ROUTER,
    ReferralRouter,
    compute_referral_route,
    rank_triage_queue,
)
from .normalizer import IngredientNormalizer, get_normalizer, normalize_generic_name
from .trie_index import MedicineTrie, autocomplete

__all__ = [
    "IngredientNormalizer",
    "assess",
    "data_report",
    "detect_signals",
    "get_normalizer",
    "normalize_generic_name",
    "poisson_upper_tail",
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
