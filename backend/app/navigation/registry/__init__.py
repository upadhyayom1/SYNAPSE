"""Registry package initializer.
Provides convenient re‑exports for the algorithm registry and selection engine.
"""

from .algorithm_metadata import AlgorithmMetadata
from .algorithm_registry import get_algorithm_class, get_metadata, list_algorithms
from .selection_engine import select_algorithm, AGENT_PROFILES, analyze_environment, is_eligible, score_algorithm

__all__ = [
    "AlgorithmMetadata",
    "get_algorithm_class",
    "get_metadata",
    "list_algorithms",
    "select_algorithm",
    "AGENT_PROFILES",
    "analyze_environment",
    "is_eligible",
    "score_algorithm",
]
