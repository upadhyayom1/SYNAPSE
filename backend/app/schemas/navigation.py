"""Navigation request, path candidate, and verification adapter schemas."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import Field

from .common import (
    FiniteFloat,
    GridPoint,
    MovementMode,
    NonNegativeFloat,
    ObjectiveType,
    PlannerType,
    PositiveFloat,
    RoboBaseModel,
    SchemaVersion,
)


class PathSearchStatus(StrEnum):
    """Outcome reported by the navigation planner."""

    FOUND = "found"
    INFEASIBLE = "infeasible"
    SEARCH_LIMIT = "search_limit"
    INVALID_INPUT = "invalid_input"


class EnvironmentSummary(RoboBaseModel):
    """Bounded, read-only summary of a frozen environment revision for agent tools."""

    schema_version: SchemaVersion = 1
    environment_id: str = Field(min_length=1, max_length=128)
    environment_revision: int = Field(ge=1)
    rows: int = Field(ge=1, le=200)
    cols: int = Field(ge=1, le=200)
    cell_size_m: PositiveFloat = 1.0
    movement_mode: MovementMode = MovementMode.FOUR
    start: GridPoint
    goal: GridPoint
    checkpoints: list[GridPoint] = Field(default_factory=list)
    obstacle_count: int = Field(ge=0)
    obstacle_density: NonNegativeFloat = Field(le=1.0)
    has_weighted_terrain: bool = False
    has_risk: bool = False
    has_energy: bool = False
    is_dynamic: bool = False
    summary_notes: str = Field(default="", max_length=1000)


class MissionConstraints(RoboBaseModel):
    """Authoritative mission and robot hard constraints for the frozen revision."""

    schema_version: SchemaVersion = 1
    environment_revision: int = Field(ge=1)
    mission_profile: str = Field(default="standard", min_length=1, max_length=64)
    allowed_movement: MovementMode = MovementMode.FOUR
    robot_radius_m: NonNegativeFloat = 0.0
    robot_speed_mps: PositiveFloat = 1.0
    turn_delay_s: NonNegativeFloat = 0.0
    min_clearance_m: NonNegativeFloat = 0.0
    max_cell_risk: NonNegativeFloat | None = None
    max_distance_m: PositiveFloat | None = None
    max_travel_time_s: PositiveFloat | None = None
    max_energy: PositiveFloat | None = None
    require_checkpoints: bool = True
    max_search_expansions: int = Field(default=50000, ge=10, le=1_000_000)
    notes: str = Field(default="", max_length=1000)


class VerifiedMetrics(RoboBaseModel):
    """Deterministic simulation and verification metrics for a route candidate."""

    distance_m: NonNegativeFloat
    turns: int = Field(ge=0)
    travel_time_s: NonNegativeFloat
    energy: NonNegativeFloat
    min_clearance_m: NonNegativeFloat
    objective_cost: FiniteFloat
    nodes_expanded: int = Field(ge=0)
    nodes_generated: int = Field(default=0, ge=0)
    compute_ms: NonNegativeFloat
    mean_risk: NonNegativeFloat = 0.0
    max_cell_risk_observed: NonNegativeFloat = 0.0


class ViolationRecord(RoboBaseModel):
    """Structured path verification failure or constraint violation."""

    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=512)
    cell: GridPoint | None = None
    severity: Literal["error", "warning"] = "error"


class VerificationResultAdapter(RoboBaseModel):
    """Authoritative path verification result returned by Member 3's verifier."""

    schema_version: SchemaVersion = 1
    evidence_id: str = Field(min_length=1, max_length=128)
    valid: bool
    environment_revision: int = Field(ge=1)
    verifier_version: str = Field(default="1.0.0", min_length=1, max_length=32)
    violations: list[ViolationRecord] = Field(default_factory=list)
    metrics: VerifiedMetrics | None = None


class PathResultAdapter(RoboBaseModel):
    """Authoritative path candidate and embedded verification from NavigationPort."""

    schema_version: SchemaVersion = 1
    candidate_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(default=1, ge=1)
    parent_candidate_id: str | None = Field(default=None, max_length=128)
    environment_revision: int = Field(ge=1)
    algorithm: PlannerType
    algorithm_params: dict[str, Any] = Field(default_factory=dict)
    objective: ObjectiveType
    status: PathSearchStatus
    path: list[GridPoint] | None = None
    path_hash: str | None = Field(default=None, max_length=128)
    verification: VerificationResultAdapter | None = None


class GeneratePathRequest(RoboBaseModel):
    """Trusted server-scoped request sent from M1 tools to M3 NavigationPort."""

    session_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    environment_revision: int = Field(ge=1)
    objective: ObjectiveType
    objective_params: dict[str, FiniteFloat] = Field(default_factory=dict)
    algorithm: PlannerType
    algorithm_params: dict[str, Any] = Field(default_factory=dict)
    parent_candidate_id: str | None = Field(default=None, max_length=128)
    revision: int = Field(default=1, ge=1)


class EvaluatePathRequest(RoboBaseModel):
    """Trusted request to independently evaluate or re-verify a candidate path."""

    session_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    environment_revision: int = Field(ge=1)
    candidate_id: str = Field(min_length=1, max_length=128)
    path: list[GridPoint] = Field(min_length=1)
    objective: ObjectiveType
    algorithm: PlannerType
