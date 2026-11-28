"""Data structures for algorithm metadata.

Each algorithm registers an :class:`AlgorithmMetadata` instance describing its
capabilities and configuration requirements.  The registry uses this information
for eligibility filtering and suitability scoring.
"""

from dataclasses import dataclass
from typing import List, Dict, Any


@dataclass(frozen=True)
class AlgorithmMetadata:
    """Metadata describing a path‑finding algorithm.

    Attributes
    ----------
    algorithm_id: str
        Unique identifier used in the registry and API.
    display_name: str
    description: str
    movement_modes: List[str]
        Supported movement modes – ``"four"`` and/or ``"eight"``.
    supports_weighted_terrain: bool
    supports_risk: bool
    supports_energy: bool
    supports_dynamic: bool
    heuristic: bool
        Whether the algorithm uses a heuristic (A*‑family).
    optimal: bool
        Guarantees optimality under its supported cost model.
    config_params: Dict[str, Any]
        Parameter names and default values accepted by the algorithm constructor.
    """

    algorithm_id: str
    display_name: str
    description: str
    movement_modes: List[str]
    supports_weighted_terrain: bool
    supports_risk: bool
    supports_energy: bool
    supports_dynamic: bool
    heuristic: bool
    optimal: bool
    config_params: Dict[str, Any]
