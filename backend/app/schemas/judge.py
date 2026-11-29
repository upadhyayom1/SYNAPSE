"""Member 2 judge, scoring, eligibility, and verdict schemas."""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Any

from pydantic import Field, field_validator, model_validator

from app.schemas.agent import ModelProfile, ResourceUsage
from app.schemas.common import CamelModel
from app.schemas.evidence import Claim
from app.schemas.navigation import Environment, MissionConfig, RobotConfig

SCORING_METRIC_KEYS: tuple[str, ...] = (
    "distance_m",
    "travel_time_s",
    "turns",
    "min_clearance_m",
    "energy",
    "compute_ms",
)


class MetricDirection(StrEnum):
    """Optimization direction for normalized scoring utilities."""

    LOWER_IS_BETTER = "lower_is_better"
    HIGHER_IS_BETTER = "higher_is_better"


class MissionPreset(StrEnum):
    """Configured judge scoring priority profiles."""

    WAREHOUSE = "warehouse"
    EMERGENCY = "emergency"
    INSPECTION = "inspection"
    BALANCED = "balanced"
    CUSTOM = "custom"


class TieBreakPolicy(StrEnum):
    """Deterministic tie-break order when candidate scores are tied."""

    CLEARANCE_THEN_DISTANCE_THEN_ID = "clearance_then_distance_then_id"
    DISTANCE_THEN_CLEARANCE_THEN_ID = "distance_then_clearance_then_id"


class MetricAnchor(CamelModel):
    """Fixed scenario-level normalization bounds [lower, upper]."""

    metric_key: str = Field(min_length=1)
    lower: float
    upper: float
    direction: MetricDirection
    unit: str = ""

    @field_validator("lower", "upper")
    @classmethod
    def _must_be_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Normalization anchor bounds must be finite.")
        return value

    @model_validator(mode="after")
    def _validate_bounds(self) -> MetricAnchor:
        if self.lower > self.upper:
            raise ValueError(
                f"MetricAnchor '{self.metric_key}' has reversed bounds: "
                f"lower={self.lower} > upper={self.upper}."
            )
        return self


class JudgeWeights(CamelModel):
    """Non-negative scoring weights across canonical navigation metrics."""

    distance_m: float = Field(default=0.20, ge=0.0)
    travel_time_s: float = Field(default=0.25, ge=0.0)
    turns: float = Field(default=0.15, ge=0.0)
    min_clearance_m: float = Field(default=0.20, ge=0.0)
    energy: float = Field(default=0.15, ge=0.0)
    compute_ms: float = Field(default=0.05, ge=0.0)

    @field_validator(
        "distance_m",
        "travel_time_s",
        "turns",
        "min_clearance_m",
        "energy",
        "compute_ms",
    )
    @classmethod
    def _finite_non_negative(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0.0:
            raise ValueError("Judge weights must be finite and non-negative.")
        return value

    @model_validator(mode="after")
    def _positive_total(self) -> JudgeWeights:
        if self.total_weight() <= 0.0:
            raise ValueError("Judge weights must have a strictly positive total.")
        return self

    def as_dict(self) -> dict[str, float]:
        """Return weights keyed by canonical metric name."""
        return {
            "distance_m": self.distance_m,
            "travel_time_s": self.travel_time_s,
            "turns": self.turns,
            "min_clearance_m": self.min_clearance_m,
            "energy": self.energy,
            "compute_ms": self.compute_ms,
        }

    def total_weight(self) -> float:
        """Return sum of all configured metric weights."""
        return sum(self.as_dict().values())

    def normalized(self) -> dict[str, float]:
        """Return weights normalized to sum to 1.0."""
        total = self.total_weight()
        return {k: v / total for k, v in self.as_dict().items()}

    @classmethod
    def for_preset(cls, preset: MissionPreset) -> JudgeWeights:
        """Return documented default weights for a mission preset."""
        presets: dict[MissionPreset, dict[str, float]] = {
            MissionPreset.WAREHOUSE: {
                "distance_m": 0.15,
                "travel_time_s": 0.30,
                "turns": 0.15,
                "min_clearance_m": 0.20,
                "energy": 0.15,
                "compute_ms": 0.05,
            },
            MissionPreset.EMERGENCY: {
                "distance_m": 0.10,
                "travel_time_s": 0.35,
                "turns": 0.05,
                "min_clearance_m": 0.35,
                "energy": 0.10,
                "compute_ms": 0.05,
            },
            MissionPreset.INSPECTION: {
                "distance_m": 0.15,
                "travel_time_s": 0.15,
                "turns": 0.15,
                "min_clearance_m": 0.35,
                "energy": 0.15,
                "compute_ms": 0.05,
            },
            MissionPreset.BALANCED: {
                "distance_m": 0.20,
                "travel_time_s": 0.25,
                "turns": 0.15,
                "min_clearance_m": 0.20,
                "energy": 0.15,
                "compute_ms": 0.05,
            },
            MissionPreset.CUSTOM: {
                "distance_m": 0.20,
                "travel_time_s": 0.25,
                "turns": 0.15,
                "min_clearance_m": 0.20,
                "energy": 0.15,
                "compute_ms": 0.05,
            },
        }
        return cls(**presets[preset])


def build_scenario_anchors(
    environment: Environment,
    robot: RobotConfig,
    mission: MissionConfig,
) -> dict[str, MetricAnchor]:
    """Derive deterministic fixed pre-run anchors solely from scenario geometry and limits."""
    span_cells = max(environment.width + environment.height, 4)
    manhattan_cells = abs(environment.goal[0] - environment.start[0]) + abs(
        environment.goal[1] - environment.start[1]
    )
    min_dist = max(0.0, manhattan_cells * environment.cell_size_m)
    max_dist = (
        mission.max_distance_m
        or robot.max_distance_m
        or (float(environment.width * environment.height) * environment.cell_size_m)
    )
    max_dist = max(max_dist, min_dist + environment.cell_size_m)

    min_time = min_dist / robot.speed_mps
    max_turns = float(max(span_cells, 8))
    max_time = (
        mission.max_travel_time_s
        or robot.max_travel_time_s
        or ((max_dist / robot.speed_mps) + (max_turns * robot.turn_delay_s))
    )
    max_time = max(max_time, min_time + 1.0)

    min_energy = min_dist * robot.energy_per_meter
    max_energy = (
        mission.max_energy
        or robot.max_energy
        or ((max_dist * robot.energy_per_meter * 2.0) + (max_turns * robot.energy_per_turn))
    )
    max_energy = max(max_energy, min_energy + 1.0)

    min_clearance = max(
        0.0,
        mission.min_clearance_m if mission.min_clearance_m is not None else robot.min_clearance_m,
    )
    max_clearance = max(
        min_clearance + environment.cell_size_m,
        0.5 * min(environment.width, environment.height) * environment.cell_size_m,
    )

    max_compute_ms = mission.max_planner_time_ms or 500.0

    return {
        "distance_m": MetricAnchor(
            metric_key="distance_m",
            lower=min_dist,
            upper=max_dist,
            direction=MetricDirection.LOWER_IS_BETTER,
            unit="m",
        ),
        "travel_time_s": MetricAnchor(
            metric_key="travel_time_s",
            lower=min_time,
            upper=max_time,
            direction=MetricDirection.LOWER_IS_BETTER,
            unit="s",
        ),
        "turns": MetricAnchor(
            metric_key="turns",
            lower=0.0,
            upper=max_turns,
            direction=MetricDirection.LOWER_IS_BETTER,
            unit="count",
        ),
        "min_clearance_m": MetricAnchor(
            metric_key="min_clearance_m",
            lower=min_clearance,
            upper=max_clearance,
            direction=MetricDirection.HIGHER_IS_BETTER,
            unit="m",
        ),
        "energy": MetricAnchor(
            metric_key="energy",
            lower=min_energy,
            upper=max_energy,
            direction=MetricDirection.LOWER_IS_BETTER,
            unit="modeled_units",
        ),
        "compute_ms": MetricAnchor(
            metric_key="compute_ms",
            lower=0.0,
            upper=max_compute_ms,
            direction=MetricDirection.LOWER_IS_BETTER,
            unit="ms",
        ),
    }


class JudgeConfig(CamelModel):
    """Configuration governing deterministic scoring and AI judge decisions."""

    schema_version: int = 1
    criteria_version: str = Field(default="1.0.0", min_length=1)
    preset: MissionPreset = MissionPreset.BALANCED
    weights: JudgeWeights = Field(default_factory=JudgeWeights)
    anchors: dict[str, MetricAnchor] = Field(default_factory=dict)
    score_tolerance: float = Field(default=2.0, ge=0.0)
    tie_break_policy: TieBreakPolicy = TieBreakPolicy.CLEARANCE_THEN_DISTANCE_THEN_ID
    max_judge_calls: int = Field(default=2, ge=1, le=5)
    allow_read_only_verification: bool = False
    neutral_zero_range_utility: float = Field(default=0.5, ge=0.0, le=1.0)
    model_profile: ModelProfile = Field(default_factory=ModelProfile)

    @field_validator("score_tolerance", "neutral_zero_range_utility")
    @classmethod
    def _finite_float(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Judge numeric config fields must be finite.")
        return value

    @model_validator(mode="after")
    def _validate_anchors(self) -> JudgeConfig:
        for key, anchor in self.anchors.items():
            if anchor.metric_key != key:
                raise ValueError(
                    f"Anchor key '{key}' does not match anchor.metric_key '{anchor.metric_key}'."
                )
        return self

    @classmethod
    def from_preset(
        cls,
        preset: MissionPreset,
        *,
        anchors: dict[str, MetricAnchor] | None = None,
        score_tolerance: float = 2.0,
        model_profile: ModelProfile | None = None,
    ) -> JudgeConfig:
        """Construct a JudgeConfig initialized with the documented preset weights."""
        return cls(
            preset=preset,
            weights=JudgeWeights.for_preset(preset),
            anchors=anchors or {},
            score_tolerance=score_tolerance,
            model_profile=model_profile or ModelProfile(),
        )


class ExclusionReason(CamelModel):
    """Typed reason a candidate failed deterministic eligibility checks."""

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)


class ExcludedCandidate(CamelModel):
    """Candidate excluded prior to scoring alongside all failure reasons."""

    candidate_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    reasons: list[ExclusionReason] = Field(min_length=1)


class MetricScoreDetail(CamelModel):
    """Transparent per-metric normalization and weighted score contribution."""

    metric_key: str = Field(min_length=1)
    raw_value: float
    unit: str
    direction: MetricDirection
    lower_anchor: float
    upper_anchor: float
    utility: float
    original_weight: float
    normalized_weight: float
    weighted_contribution: float


class CandidateScoreBreakdown(CamelModel):
    """Complete deterministic scoring record for one eligible candidate."""

    candidate_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    rank: int = Field(ge=1)
    total_score: float
    metrics: dict[str, MetricScoreDetail]
    policy_version: str = Field(min_length=1)
    tie_break_policy: TieBreakPolicy
    verified_clearance_m: float
    verified_distance_m: float


class JudgeDecisionOutcome(StrEnum):
    """Typed outcome of the evaluation and judging stage."""

    SELECTED = "selected"
    SELECTED_WITH_FALLBACK = "selected_with_fallback"
    NO_FEASIBLE_CANDIDATE = "no_feasible_candidate"
    SEARCH_LIMIT = "search_limit"
    PROVEN_INFEASIBLE = "proven_infeasible"
    INVALID_CANDIDATES = "invalid_candidates"
    EXECUTION_FAILURE = "execution_failure"


class AlternativeSummary(CamelModel):
    """Judge explanation for why a competing candidate was not chosen."""

    candidate_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class JudgeRawDecision(CamelModel):
    """Structured output schema requested from the AI judge model."""

    selected_candidate_id: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    constraint_satisfaction_summary: str = Field(min_length=1)
    key_trade_offs: list[str] = Field(default_factory=list)
    rejected_alternatives: list[AlternativeSummary] = Field(default_factory=list)
    cited_evidence_ids: list[str] = Field(default_factory=list)
    cited_claims: list[Claim] = Field(default_factory=list)
    debate_influenced_outcome: bool = False
    debate_influence_summary: str = Field(min_length=1)
    override_justification: str | None = None


class JudgeVerdict(CamelModel):
    """Validated final decision record produced by the judging subsystem."""

    schema_version: int = 1
    outcome: JudgeDecisionOutcome
    selected_candidate_id: str | None = None
    ranked_candidates: list[CandidateScoreBreakdown] = Field(default_factory=list)
    excluded_candidates: list[ExcludedCandidate] = Field(default_factory=list)
    rationale: str = Field(min_length=1)
    constraint_satisfaction_summary: str = ""
    key_trade_offs: list[str] = Field(default_factory=list)
    rejected_alternatives: list[AlternativeSummary] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    debate_influenced_outcome: bool = False
    debate_influence_summary: str = ""
    criteria_version: str = Field(min_length=1)
    weights: dict[str, float]
    normalized_weights: dict[str, float]
    anchors: dict[str, MetricAnchor]
    score_tolerance: float
    tie_break_policy: TieBreakPolicy
    environment_revision: int = Field(ge=1)
    fallback_used: bool = False
    degraded_ai_judgment: bool = False
    fallback_reason: str | None = None
    selection_policy_used: str = Field(default="ai_judge_validated", min_length=1)
    validation_errors: list[str] = Field(default_factory=list)
    repair_attempted: bool = False
    judge_usage: ResourceUsage = Field(default_factory=ResourceUsage)
    manual_override: dict[str, Any] | None = None
