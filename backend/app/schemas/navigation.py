"""Canonical Member 3 navigation contracts (G0 baseline shared schema)."""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.common import CamelModel, utc_now

GridCell = tuple[int, int]


class ObjectiveType(StrEnum):
    """Supported deterministic navigation optimization objectives."""

    SHORTEST_PATH = "shortest_path"
    FASTEST_TRAVEL = "fastest_travel"
    LEAST_TURNS = "least_turns"
    SAFETY = "safety"
    ENERGY_EFFICIENCY = "energy_efficiency"
    COMPUTATIONAL_EFFICIENCY = "computational_efficiency"
    BALANCED = "balanced"
    CUSTOM = "custom"


class PlannerType(StrEnum):
    """Supported deterministic path-planning algorithms."""

    ASTAR = "astar"
    DIJKSTRA = "dijkstra"
    BFS = "bfs"
    WEIGHTED_ASTAR = "weighted_astar"


class PathOutcome(StrEnum):
    """Authoritative navigation planner outcomes."""

    FOUND = "found"
    INFEASIBLE = "infeasible"
    SEARCH_LIMIT = "search_limit"
    INVALID_INPUT = "invalid_input"


class TerrainCell(CamelModel):
    """Terrain modifiers applied to a specific grid cell."""

    row: int = Field(ge=0)
    col: int = Field(ge=0)
    terrain_type: str = Field(min_length=1)
    cost_factor: float = Field(default=1.0, gt=0.0)
    speed_factor: float = Field(default=1.0, gt=0.0)
    energy_factor: float = Field(default=1.0, gt=0.0)
    risk_factor: float = Field(default=0.0, ge=0.0)

    @field_validator("cost_factor", "speed_factor", "energy_factor", "risk_factor")
    @classmethod
    def _ensure_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Terrain modifier values must be finite.")
        return value


class Environment(CamelModel):
    """Immutable 2D grid environment snapshot for a single run revision."""

    schema_version: int = 1
    id: str = Field(min_length=1)
    revision: int = Field(default=1, ge=1)
    name: str = Field(default="default-environment", min_length=1)
    width: int = Field(ge=5, le=60)
    height: int = Field(ge=5, le=60)
    cell_size_m: float = Field(default=1.0, gt=0.0)
    start: GridCell
    goal: GridCell
    obstacles: list[GridCell] = Field(default_factory=list)
    terrain: list[TerrainCell] = Field(default_factory=list)
    hazards: list[GridCell] = Field(default_factory=list)
    checkpoints: list[GridCell] = Field(default_factory=list)
    border_is_obstacle: bool = True

    @field_validator("cell_size_m")
    @classmethod
    def _finite_cell_size(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("cell_size_m must be finite.")
        return value

    @model_validator(mode="after")
    def _validate_grid_coordinates(self) -> Environment:
        def _in_bounds(cell: GridCell) -> bool:
            r, c = cell
            return 0 <= r < self.height and 0 <= c < self.width

        for label, cell in (("start", self.start), ("goal", self.goal)):
            if not _in_bounds(cell):
                raise ValueError(f"{label} cell {cell} is out of grid bounds.")

        obstacle_set = set(self.obstacles)
        for cell in self.obstacles:
            if not _in_bounds(cell):
                raise ValueError(f"Obstacle cell {cell} is out of grid bounds.")
        if self.start in obstacle_set:
            raise ValueError("Start cell cannot overlap an obstacle.")
        if self.goal in obstacle_set:
            raise ValueError("Goal cell cannot overlap an obstacle.")

        for cell in self.hazards:
            if not _in_bounds(cell):
                raise ValueError(f"Hazard cell {cell} is out of grid bounds.")

        for cell in self.checkpoints:
            if not _in_bounds(cell):
                raise ValueError(f"Checkpoint cell {cell} is out of grid bounds.")
            if cell in obstacle_set:
                raise ValueError(f"Checkpoint cell {cell} cannot overlap an obstacle.")

        for t in self.terrain:
            if not _in_bounds((t.row, t.col)):
                raise ValueError(f"Terrain cell {(t.row, t.col)} is out of grid bounds.")

        return self


class RobotConfig(CamelModel):
    """Robot kinematic, footprint, and resource model configuration."""

    schema_version: int = 1
    radius_m: float = Field(default=0.3, ge=0.0)
    speed_mps: float = Field(default=1.0, gt=0.0)
    movement_mode: Literal["four_way", "eight_way"] = "four_way"
    initial_heading: str | None = None
    turn_delay_s: float = Field(default=0.5, ge=0.0)
    energy_per_meter: float = Field(default=1.0, gt=0.0)
    energy_per_turn: float = Field(default=0.2, ge=0.0)
    min_clearance_m: float = Field(default=0.0, ge=0.0)
    max_distance_m: float | None = Field(default=None, gt=0.0)
    max_travel_time_s: float | None = Field(default=None, gt=0.0)
    max_energy: float | None = Field(default=None, gt=0.0)
    allowed_terrain: list[str] | None = None

    @field_validator(
        "radius_m",
        "speed_mps",
        "turn_delay_s",
        "energy_per_meter",
        "energy_per_turn",
        "min_clearance_m",
    )
    @classmethod
    def _ensure_finite_floats(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Robot configuration numeric values must be finite.")
        return value


class MissionConfig(CamelModel):
    """Mission constraints and hard rules bound to an environment revision."""

    schema_version: int = 1
    environment_revision: int = Field(ge=1)
    purpose: str = Field(default="balanced", min_length=1)
    require_ordered_checkpoints: bool = True
    allowed_terrain: list[str] | None = None
    checkpoints: list[GridCell] = Field(default_factory=list)
    max_distance_m: float | None = Field(default=None, gt=0.0)
    max_travel_time_s: float | None = Field(default=None, gt=0.0)
    max_energy: float | None = Field(default=None, gt=0.0)
    min_clearance_m: float | None = Field(default=None, ge=0.0)
    max_nodes_expanded: int | None = Field(default=None, ge=1)
    max_planner_time_ms: float | None = Field(default=None, gt=0.0)
    hard_constraints: dict[str, Any] = Field(default_factory=dict)


class Violation(CamelModel):
    """Structured navigation constraint or geometry violation."""

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    cell: GridCell | None = None
    segment_index: int | None = Field(default=None, ge=0)
    severity: Literal["hard", "warning"] = "hard"


class NavigationMetrics(CamelModel):
    """Authoritative verified path metrics computed by Member 3."""

    distance_m: float
    turns: int = Field(ge=0)
    travel_time_s: float
    energy: float
    energy_unit: str = "modeled_units"
    min_clearance_m: float
    objective_cost: float
    objective_cost_unit: str = "objective_units"
    compute_ms: float
    nodes_expanded: int = Field(ge=0)
    nodes_generated: int = Field(ge=0)

    def all_scoring_metrics_finite(self) -> bool:
        """Return True iff every metric used in scoring is finite and non-negative."""
        values = (
            self.distance_m,
            float(self.turns),
            self.travel_time_s,
            self.energy,
            self.min_clearance_m,
            self.compute_ms,
        )
        return all(math.isfinite(v) and v >= 0.0 for v in values)


class VerificationResult(CamelModel):
    """Authoritative verification evidence emitted by Member 3's verifier."""

    schema_version: int = 1
    evidence_id: str = Field(min_length=1)
    candidate_id: str | None = None
    valid: bool
    outcome: PathOutcome | None = None
    violations: list[Violation] = Field(default_factory=list)
    metrics: NavigationMetrics | None = None
    reaches_goal: bool = False
    checkpoints_satisfied: bool = True
    hard_constraints_satisfied: bool = False
    verifier_version: str = Field(default="1.0.0", min_length=1)
    environment_revision: int = Field(ge=1)
    path_hash: str = Field(min_length=1)
    verified_at: datetime = Field(default_factory=utc_now)


class PathResult(CamelModel):
    """Authoritative path planning and verification result produced by Member 3."""

    schema_version: int = 1
    candidate_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    revision: int = Field(default=1, ge=1)
    parent_candidate_id: str | None = None
    environment_revision: int = Field(ge=1)
    path: list[GridCell] = Field(default_factory=list)
    algorithm: PlannerType
    objective: ObjectiveType
    objective_params: dict[str, float] = Field(default_factory=dict)
    outcome: PathOutcome
    verification: VerificationResult
    path_hash: str = Field(min_length=1)
    planner_proof_infeasible: bool = False
    planner_metadata: dict[str, Any] = Field(default_factory=dict)


class GeneratePathRequest(CamelModel):
    """Typed request for Member 3 NavigationPort.generate."""

    agent_id: str = Field(min_length=1)
    candidate_id: str | None = None
    revision: int = Field(default=1, ge=1)
    parent_candidate_id: str | None = None
    environment: Environment
    robot: RobotConfig
    mission: MissionConfig
    objective: ObjectiveType
    objective_params: dict[str, float] = Field(default_factory=dict)
    algorithm: PlannerType = PlannerType.ASTAR
    limits: dict[str, Any] = Field(default_factory=dict)


class EvaluatePathRequest(CamelModel):
    """Typed request for Member 3 NavigationPort.evaluate."""

    candidate_id: str | None = None
    path: list[GridCell]
    environment: Environment
    robot: RobotConfig
    mission: MissionConfig
