"""Algorithm registry for navigation engine.

The registry holds a mapping from algorithm IDs to their concrete class and
metadata.  It provides helper functions used by the selection engine.
"""

from typing import Dict, Type

from ..algorithms import (
    BFS,
    Dijkstra,
    AStar,
    WeightedAStar,
    RiskAwareAStar,
    MultiObjectiveAStar,
    DStarLite,
)
from .algorithm_metadata import AlgorithmMetadata

# ---------------------------------------------------------------------
# Metadata definitions – each entry mirrors the capabilities of the class.
# ---------------------------------------------------------------------
_METADATA: Dict[str, AlgorithmMetadata] = {
    "bfs": AlgorithmMetadata(
        algorithm_id="bfs",
        display_name="Breadth‑First Search",
        description="Unweighted shortest‑step search (four‑direction only).",
        movement_modes=["four"],
        supports_weighted_terrain=False,
        supports_risk=False,
        supports_energy=False,
        supports_dynamic=False,
        heuristic=False,
        optimal=True,
        config_params={},
    ),
    "dijkstra": AlgorithmMetadata(
        algorithm_id="dijkstra",
        display_name="Dijkstra",
        description="Weighted shortest‑path search supporting terrain costs.",
        movement_modes=["four", "eight"],
        supports_weighted_terrain=True,
        supports_risk=False,
        supports_energy=False,
        supports_dynamic=False,
        heuristic=False,
        optimal=True,
        config_params={},
    ),
    "astar": AlgorithmMetadata(
        algorithm_id="astar",
        display_name="A*",
        description="Heuristic search with admissible Manhattan/Octile heuristic.",
        movement_modes=["four", "eight"],
        supports_weighted_terrain=True,
        supports_risk=False,
        supports_energy=False,
        supports_dynamic=False,
        heuristic=True,
        optimal=True,
        config_params={},
    ),
    "weighted_astar": AlgorithmMetadata(
        algorithm_id="weighted_astar",
        display_name="Weighted A*",
        description="A* with heuristic weight >=1 (sub‑optimal when >1).",
        movement_modes=["four", "eight"],
        supports_weighted_terrain=True,
        supports_risk=False,
        supports_energy=False,
        supports_dynamic=False,
        heuristic=True,
        optimal=False,
        config_params={"weight": 1.5},
    ),
    "risk_astar": AlgorithmMetadata(
        algorithm_id="risk_astar",
        display_name="Risk‑Aware A*",
        description="A* that incorporates risk into edge cost and can enforce hard risk limits.",
        movement_modes=["four", "eight"],
        supports_weighted_terrain=True,
        supports_risk=True,
        supports_energy=False,
        supports_dynamic=False,
        heuristic=True,
        optimal=False,
        config_params={"risk_weight": 1.0, "max_cell_risk": None},
    ),
    "multiobj_astar": AlgorithmMetadata(
        algorithm_id="multiobj_astar",
        display_name="Multi‑Objective A*",
        description="Weighted‑sum multi‑objective A* (distance, terrain, risk, energy).",
        movement_modes=["four", "eight"],
        supports_weighted_terrain=True,
        supports_risk=True,
        supports_energy=True,
        supports_dynamic=False,
        heuristic=True,
        optimal=False,
        config_params={"alpha": 1.0, "beta": 1.0, "gamma": 1.0, "delta": 1.0},
    ),
    "dstar_lite": AlgorithmMetadata(
        algorithm_id="dstar_lite",
        display_name="D* Lite",
        description="Incremental replanning algorithm for dynamic environments.",
        movement_modes=["four", "eight"],
        supports_weighted_terrain=True,
        supports_risk=False,
        supports_energy=False,
        supports_dynamic=True,
        heuristic=False,
        optimal=True,
        config_params={},
    ),
}

# Mapping from ID to concrete algorithm class
_ALGO_CLASS: Dict[str, Type] = {
    "bfs": BFS,
    "dijkstra": Dijkstra,
    "astar": AStar,
    "weighted_astar": WeightedAStar,
    "risk_astar": RiskAwareAStar,
    "multiobj_astar": MultiObjectiveAStar,
    "dstar_lite": DStarLite,
}


def get_algorithm_class(algorithm_id: str):
    """Return the algorithm class for *algorithm_id*.

    Raises ``KeyError`` if the ID is unknown.
    """
    return _ALGO_CLASS[algorithm_id]


def get_metadata(algorithm_id: str) -> AlgorithmMetadata:
    return _METADATA[algorithm_id]


def list_algorithms() -> Dict[str, AlgorithmMetadata]:
    """Return a shallow copy of the metadata mapping keyed by algorithm ID."""
    return dict(_METADATA)

__all__ = [
    "AlgorithmMetadata",
    "get_algorithm_class",
    "get_metadata",
    "list_algorithms",
]
