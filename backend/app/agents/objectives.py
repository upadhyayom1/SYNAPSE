"""Configurable objective registry and parameter validation for RoboDebate agents."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.navigation.registry import list_algorithms
from app.schemas.common import ObjectiveType, PlannerType


@dataclass(frozen=True, slots=True)
class ObjectiveSpec:
    """Metadata and validation specification for a supported agent objective."""

    objective: ObjectiveType
    display_name: str
    description: str
    primary_metrics: tuple[str, ...]
    recommended_planners: tuple[PlannerType, ...]
    default_params: dict[str, float]
    allowed_param_keys: frozenset[str]
    navigation_profile_id: str
    guidance: str


_CUSTOM_WEIGHT_KEYS = frozenset(
    {
        "distance_weight",
        "terrain_weight",
        "risk_weight",
        "energy_weight",
        "turn_weight",
        "clearance_weight",
    }
)

_OBJECTIVE_SPECS: dict[ObjectiveType, ObjectiveSpec] = {
    ObjectiveType.SHORTEST_PATH: ObjectiveSpec(
        objective=ObjectiveType.SHORTEST_PATH,
        display_name="Shortest Path",
        description="Minimize total geometric path distance from start to goal.",
        primary_metrics=("distance_m",),
        recommended_planners=(
            PlannerType.ASTAR,
            PlannerType.DIJKSTRA,
            PlannerType.WEIGHTED_ASTAR,
            PlannerType.BFS,
        ),
        default_params={"heuristic_weight": 1.0},
        allowed_param_keys=frozenset({"heuristic_weight"}),
        navigation_profile_id="optimizer",
        guidance="Prioritize minimal distance_m while strictly respecting hard safety constraints.",
    ),
    ObjectiveType.SAFETY: ObjectiveSpec(
        objective=ObjectiveType.SAFETY,
        display_name="Safety & Clearance",
        description="Maximize obstacle clearance and minimize traversal risk exposure.",
        primary_metrics=("min_clearance_m", "max_cell_risk_observed", "mean_risk"),
        recommended_planners=(
            PlannerType.RISK_ASTAR,
            PlannerType.MULTIOBJ_ASTAR,
            PlannerType.DIJKSTRA,
        ),
        default_params={"risk_weight": 2.0, "clearance_weight": 1.0},
        allowed_param_keys=frozenset({"risk_weight", "clearance_weight", "max_cell_risk"}),
        navigation_profile_id="safety",
        guidance=(
            "Prioritize higher min_clearance_m and lower risk scores; challenge tight corridors "
            "and high-risk cells."
        ),
    ),
    ObjectiveType.LEAST_TURNS: ObjectiveSpec(
        objective=ObjectiveType.LEAST_TURNS,
        display_name="Least Turns",
        description="Minimize heading changes and sharp maneuvers, breaking ties by distance.",
        primary_metrics=("turns", "distance_m"),
        recommended_planners=(PlannerType.ASTAR, PlannerType.DIJKSTRA),
        default_params={"turn_weight": 1.5, "distance_weight": 1.0},
        allowed_param_keys=frozenset({"turn_weight", "distance_weight"}),
        navigation_profile_id="optimizer",
        guidance=(
            "Prioritize smooth trajectories with fewer turns while keeping distance reasonable."
        ),
    ),
    ObjectiveType.FASTEST_TRAVEL: ObjectiveSpec(
        objective=ObjectiveType.FASTEST_TRAVEL,
        display_name="Fastest Travel Time",
        description="Minimize modeled travel time accounting for terrain speed and turn delays.",
        primary_metrics=("travel_time_s", "distance_m", "turns"),
        recommended_planners=(
            PlannerType.ASTAR,
            PlannerType.DIJKSTRA,
            PlannerType.WEIGHTED_ASTAR,
        ),
        default_params={"terrain_weight": 1.0, "turn_weight": 0.5},
        allowed_param_keys=frozenset({"terrain_weight", "turn_weight", "heuristic_weight"}),
        navigation_profile_id="cost",
        guidance=(
            "Prioritize lower modeled travel_time_s (distinct from planner compute_ms), "
            "avoiding slow terrain and unnecessary turns."
        ),
    ),
    ObjectiveType.ENERGY_EFFICIENCY: ObjectiveSpec(
        objective=ObjectiveType.ENERGY_EFFICIENCY,
        display_name="Energy Efficiency",
        description="Minimize modeled movement, terrain, and turning energy expenditure.",
        primary_metrics=("energy", "distance_m"),
        recommended_planners=(
            PlannerType.MULTIOBJ_ASTAR,
            PlannerType.DIJKSTRA,
            PlannerType.ASTAR,
        ),
        default_params={"energy_weight": 1.5, "terrain_weight": 0.5, "turn_weight": 0.25},
        allowed_param_keys=frozenset({"energy_weight", "terrain_weight", "turn_weight"}),
        navigation_profile_id="cost",
        guidance="Minimize modeled energy consumption across terrain and maneuvers.",
    ),
    ObjectiveType.COMPUTATIONAL_EFFICIENCY: ObjectiveSpec(
        objective=ObjectiveType.COMPUTATIONAL_EFFICIENCY,
        display_name="Computational Efficiency",
        description="Achieve bounded-suboptimal valid routes with minimal search expansions.",
        primary_metrics=("nodes_expanded", "compute_ms", "distance_m"),
        recommended_planners=(
            PlannerType.WEIGHTED_ASTAR,
            PlannerType.ASTAR,
            PlannerType.BFS,
        ),
        default_params={"heuristic_weight": 1.5},
        allowed_param_keys=frozenset({"heuristic_weight"}),
        navigation_profile_id="optimizer",
        guidance=(
            "Favor low nodes_expanded and compute_ms while keeping solution quality competitive "
            "and valid."
        ),
    ),
    ObjectiveType.BALANCED: ObjectiveSpec(
        objective=ObjectiveType.BALANCED,
        display_name="Balanced Multi-Objective",
        description="Balance distance, terrain/time, safety risk, and energy jointly.",
        primary_metrics=("distance_m", "travel_time_s", "min_clearance_m", "energy"),
        recommended_planners=(
            PlannerType.MULTIOBJ_ASTAR,
            PlannerType.ASTAR,
            PlannerType.DIJKSTRA,
        ),
        default_params={
            "distance_weight": 0.25,
            "terrain_weight": 0.25,
            "risk_weight": 0.25,
            "energy_weight": 0.25,
        },
        allowed_param_keys=_CUSTOM_WEIGHT_KEYS,
        navigation_profile_id="balanced",
        guidance="Seek well-rounded trade-offs across all verified mission criteria.",
    ),
    ObjectiveType.CUSTOM: ObjectiveSpec(
        objective=ObjectiveType.CUSTOM,
        display_name="Custom Weighted Objective",
        description="User-configured nonnegative weighted combination of verified criteria.",
        primary_metrics=("objective_cost", "distance_m", "min_clearance_m", "energy"),
        recommended_planners=(
            PlannerType.MULTIOBJ_ASTAR,
            PlannerType.RISK_ASTAR,
            PlannerType.ASTAR,
            PlannerType.DIJKSTRA,
        ),
        default_params={
            "distance_weight": 0.4,
            "terrain_weight": 0.2,
            "risk_weight": 0.2,
            "energy_weight": 0.2,
        },
        allowed_param_keys=_CUSTOM_WEIGHT_KEYS | frozenset({"heuristic_weight", "max_cell_risk"}),
        navigation_profile_id="balanced",
        guidance="Optimize strictly according to the configured custom nonnegative weights.",
    ),
}


def get_objective_spec(objective: ObjectiveType | str) -> ObjectiveSpec:
    """Return the registered ObjectiveSpec for an objective enum or string value."""
    resolved = ObjectiveType(objective)
    return _OBJECTIVE_SPECS[resolved]


def list_objectives() -> dict[ObjectiveType, ObjectiveSpec]:
    """Return a shallow copy of the supported objective registry."""
    return dict(_OBJECTIVE_SPECS)


def validate_objective_params(
    objective: ObjectiveType | str,
    params: dict[str, float] | None = None,
) -> dict[str, float]:
    """Validate and merge objective parameters with safe finite defaults."""
    spec = get_objective_spec(objective)
    merged = dict(spec.default_params)
    if not params:
        return merged

    for key, raw_val in params.items():
        if key not in spec.allowed_param_keys:
            raise ValueError(
                f"Parameter '{key}' is not supported for objective '{spec.objective.value}'."
            )
        val = float(raw_val)
        if not math.isfinite(val):
            raise ValueError(f"Parameter '{key}' must be finite.")
        if val < 0.0:
            raise ValueError(f"Parameter '{key}' must be non-negative.")
        if key == "heuristic_weight" and val < 1.0:
            raise ValueError("heuristic_weight must be >= 1.0 to preserve valid search behavior.")
        merged[key] = val

    if spec.objective in (ObjectiveType.CUSTOM, ObjectiveType.BALANCED):
        weight_sum = sum(merged.get(k, 0.0) for k in _CUSTOM_WEIGHT_KEYS)
        if weight_sum <= 0.0:
            raise ValueError(
                f"Objective '{spec.objective.value}' requires at least one positive weight."
            )

    return merged


def is_planner_supported_by_navigation(planner: PlannerType | str) -> bool:
    """Verify planner alignment against Member 3's navigation algorithm registry."""
    resolved = PlannerType(planner)
    registered = list_algorithms()
    return resolved.value in registered
