"""Algorithm selection engine.

The engine analyses a ``GridEnvironment`` instance and an *agent profile*
(dictionary) to produce a deterministic algorithm choice.

Agent profile schema (simplified example)::

    {
        "agent_id": "optimizer",
        "objective": "distance",
        "preferences": {"weights": {"distance": 1.0, "terrain": 0.0, "risk": 0.0, "energy": 0.0}},
        "hard_constraints": {"requires_dynamic": false, "max_risk": null},
    }

The selection proceeds in four stages (as described in the project spec):

1. **Environment analysis** – compute size, obstacle density, presence of
   risk/energy variation, movement mode, and any hard safety constraints.
2. **Eligibility filtering** – discard algorithms that cannot satisfy the
   environment or the agent's hard constraints.
3. **Suitability scoring** – deterministic weighted scoring based on how well
   an algorithm matches the agent's objective and on efficiency criteria.
4. **Selection** – pick the highest‑scoring eligible algorithm; fall back to
   ``dijkstra`` if nothing else is eligible.

The output is a tuple ``(algorithm_id, config_dict, reason)`` where ``config_dict``
contains constructor arguments for the chosen algorithm (may be empty).
"""

from typing import Dict, Tuple, Any, List

from .algorithm_registry import list_algorithms, get_metadata
from .algorithm_metadata import AlgorithmMetadata
from ..grid import GridEnvironment, MovementMode

# ---------------------------------------------------------------------
# Helper: simple agent profile definitions (could be loaded from JSON later)
# ---------------------------------------------------------------------
AGENT_PROFILES: Dict[str, Dict[str, Any]] = {
    "optimizer": {
        "agent_id": "optimizer",
        "objective": "distance",
        "weights": {"distance": 1.0, "terrain": 0.2, "risk": 0.0, "energy": 0.0},
        "hard_constraints": {"requires_dynamic": False, "max_risk": None},
    },
    "safety": {
        "agent_id": "safety",
        "objective": "risk",
        "weights": {"distance": 0.1, "terrain": 0.0, "risk": 1.0, "energy": 0.0},
        "hard_constraints": {"requires_dynamic": False, "max_risk": 5.0},
    },
    "cost": {
        "agent_id": "cost",
        "objective": "terrain",
        "weights": {"distance": 0.2, "terrain": 1.0, "risk": 0.0, "energy": 0.5},
        "hard_constraints": {"requires_dynamic": False, "max_risk": None},
    },
    "adaptive": {
        "agent_id": "adaptive",
        "objective": "dynamic",
        "weights": {"distance": 0.3, "terrain": 0.3, "risk": 0.2, "energy": 0.2},
        "hard_constraints": {"requires_dynamic": True, "max_risk": None},
    },
    "balanced": {
        "agent_id": "balanced",
        "objective": "balanced",
        "weights": {"distance": 0.25, "terrain": 0.25, "risk": 0.25, "energy": 0.25},
        "hard_constraints": {"requires_dynamic": False, "max_risk": None},
    },
}

# ---------------------------------------------------------------------
# Stage 1 – Environment analysis
# ---------------------------------------------------------------------
def analyze_environment(env: GridEnvironment) -> Dict[str, Any]:
    total_cells = env.rows * env.cols
    blocked = sum(1 for r in range(env.rows) for c in range(env.cols) if env.get_cell((r, c)).is_blocked)
    obstacle_density = blocked / total_cells
    # Determine if any cell has non‑default risk or energy values
    has_risk = any(env.get_cell((r, c)).risk_score > 0 for r in range(env.rows) for c in range(env.cols))
    has_energy = any(env.get_cell((r, c)).energy_cost != 1.0 for r in range(env.rows) for c in range(env.cols))
    dynamic = any(env.get_cell((r, c)).is_dynamic for r in range(env.rows) for c in range(env.cols))
    return {
        "rows": env.rows,
        "cols": env.cols,
        "obstacle_density": obstacle_density,
        "movement_mode": env.movement.value,
        "has_risk": has_risk,
        "has_energy": has_energy,
        "dynamic": dynamic,
    }

# ---------------------------------------------------------------------
# Stage 2 – Eligibility filtering
# ---------------------------------------------------------------------
def is_eligible(alg_meta: AlgorithmMetadata, env_info: Dict[str, Any], profile: Dict[str, Any]) -> bool:
    # movement mode support
    if env_info["movement_mode"] not in alg_meta.movement_modes:
        return False
    # weighted terrain requirement
    if env_info["obstacle_density"] > 0 and not alg_meta.supports_weighted_terrain:
        # algorithms that cannot handle terrain costs are still ok if all terrain_cost == 1,
        # but we conservatively require support when any obstacle exists.
        return False
    # risk handling
    if env_info["has_risk"] and not alg_meta.supports_risk:
        return False
    # energy handling
    if env_info["has_energy"] and not alg_meta.supports_energy:
        return False
    # dynamic support
    if profile["hard_constraints"].get("requires_dynamic") and not alg_meta.supports_dynamic:
        return False
    # hard risk ceiling – if max_risk is set, algorithm must support risk to enforce it
    max_risk = profile["hard_constraints"].get("max_risk")
    if max_risk is not None and not alg_meta.supports_risk:
        return False
    return True

# ---------------------------------------------------------------------
# Stage 3 – Suitability scoring (deterministic)
# ---------------------------------------------------------------------
# Fixed scoring weights for criteria (these are deterministic and can be tuned later)
_CRITERIA_WEIGHTS = {
    "objective_match": 5.0,
    "optimal": 2.0,
    "efficiency": 1.0,
}

def score_algorithm(alg_meta: AlgorithmMetadata, profile: Dict[str, Any]) -> float:
    score = 0.0
    # Objective match – simple check if algorithm supports the primary objective
    obj = profile["objective"]
    if obj == "distance" and alg_meta.heuristic:
        score += _CRITERIA_WEIGHTS["objective_match"]
    if obj == "risk" and alg_meta.supports_risk:
        score += _CRITERIA_WEIGHTS["objective_match"]
    if obj == "terrain" and alg_meta.supports_weighted_terrain:
        score += _CRITERIA_WEIGHTS["objective_match"]
    if obj == "dynamic" and alg_meta.supports_dynamic:
        score += _CRITERIA_WEIGHTS["objective_match"]
    if obj == "balanced":
        # balanced gets a small boost for supporting many features
        feature_count = sum([
            alg_meta.supports_weighted_terrain,
            alg_meta.supports_risk,
            alg_meta.supports_energy,
            alg_meta.supports_dynamic,
            alg_meta.heuristic,
        ])
        score += feature_count * 0.5
    # Optimality bonus
    if alg_meta.optimal:
        score += _CRITERIA_WEIGHTS["optimal"]
    # Efficiency – prefer algorithms without heuristic weight (i.e., exact) when env is small
    if not alg_meta.heuristic:
        score += _CRITERIA_WEIGHTS["efficiency"]
    return score

# ---------------------------------------------------------------------
# Stage 4 – Selection
# ---------------------------------------------------------------------
def select_algorithm(env: GridEnvironment, agent_id: str) -> Tuple[str, Dict[str, Any], str]:
    if agent_id not in AGENT_PROFILES:
        raise ValueError(f"Unknown agent profile: {agent_id}")
    profile = AGENT_PROFILES[agent_id]
    env_info = analyze_environment(env)
    eligible: List[Tuple[str, AlgorithmMetadata]] = []
    for alg_id, meta in list_algorithms().items():
        if is_eligible(meta, env_info, profile):
            eligible.append((alg_id, meta))
    if not eligible:
        # fallback to Dijkstra (should always be eligible for weighted grids)
        fallback_id = "dijkstra"
        reason = "No eligible algorithm; falling back to Dijkstra"
        return fallback_id, {}, reason
    # Score each eligible algorithm
    scored = [(alg_id, meta, score_algorithm(meta, profile)) for alg_id, meta in eligible]
    # Deterministic tie‑break: sort by score descending then algorithm_id alphabetical
    scored.sort(key=lambda x: (-x[2], x[0]))
    chosen_id, chosen_meta, chosen_score = scored[0]
    # Build config dict based on metadata defaults
    config = dict(chosen_meta.config_params)
    reason = f"Selected {chosen_meta.display_name} (id={chosen_id}) with score {chosen_score:.1f} for agent '{agent_id}'."
    return chosen_id, config, reason

__all__ = ["select_algorithm", "AGENT_PROFILES", "analyze_environment", "is_eligible", "score_algorithm"]
