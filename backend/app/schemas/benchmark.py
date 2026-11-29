"""Member 2 benchmark configuration, per-run metrics, and aggregation schemas."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from app.schemas.agent import AgentConfig
from app.schemas.common import RoboBaseModel, utc_now
from app.schemas.judge import JudgeConfig, JudgeDecisionOutcome
from app.schemas.navigation import EnvironmentSummary, MissionConstraints
from app.schemas.orchestration import DebateStatus, ExecutionBudgets, StopReason


class BenchmarkMode(StrEnum):
    """Supported experimental comparison arms."""

    MODE_A_SINGLE_AGENT = "mode_a_single_agent"
    MODE_B_MULTI_AGENT_NO_DEBATE = "mode_b_multi_agent_no_debate"
    MODE_C_MULTI_AGENT_DEBATE = "mode_c_multi_agent_debate"


class BenchmarkBudgetPolicy(StrEnum):
    """Budget alignment policy across benchmark arms."""

    UNRESTRICTED = "unrestricted"
    MATCHED_BUDGET = "matched_budget"


class BenchmarkScenario(RoboBaseModel):
    """Single scenario specification evaluated across comparable benchmark arms."""

    scenario_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = ""
    environment_summary: EnvironmentSummary
    mission_constraints: MissionConstraints
    agents: list[AgentConfig] = Field(min_length=2, max_length=8)
    single_agent: AgentConfig | None = None
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    budgets: ExecutionBudgets = Field(default_factory=ExecutionBudgets)
    seeds: list[int | None] = Field(default_factory=lambda: [None], min_length=1)

    @model_validator(mode="after")
    def _validate_scenario(self) -> BenchmarkScenario:
        if (
            self.mission_constraints.environment_revision
            != self.environment_summary.environment_revision
        ):
            raise ValueError(
                f"Scenario '{self.scenario_id}': mission_constraints.environment_revision "
                "must match environment_summary.environment_revision."
            )
        ids = [a.agent_id for a in self.agents]
        if len(set(ids)) != len(ids):
            raise ValueError(f"Scenario '{self.scenario_id}': agent IDs must be unique.")
        return self


class BenchmarkConfig(RoboBaseModel):
    """Top-level configuration for a multi-arm RoboDebate benchmark experiment."""

    schema_version: int = 1
    benchmark_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    scenarios: list[BenchmarkScenario] = Field(min_length=1)
    modes: list[BenchmarkMode] = Field(
        default_factory=lambda: [
            BenchmarkMode.MODE_A_SINGLE_AGENT,
            BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE,
            BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE,
        ],
        min_length=1,
    )
    budget_policy: BenchmarkBudgetPolicy = BenchmarkBudgetPolicy.UNRESTRICTED
    reuse_frozen_initial_proposals: bool = True
    max_concurrent_runs: int = Field(default=1, ge=1, le=8)
    is_synthetic_fixture: bool = False


class BenchmarkRunRecord(RoboBaseModel):
    """Actual recorded metrics and outcome for one benchmark arm execution."""

    run_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    mode: BenchmarkMode
    trial_index: int = Field(ge=0)
    seed: int | None = None
    is_baseline: bool
    session_id: str = Field(min_length=1)
    status: DebateStatus
    verdict_outcome: JudgeDecisionOutcome | None = None
    stop_reason: StopReason
    is_degraded: bool = False
    valid_candidate_found: bool = False
    constraint_satisfied: bool = False
    selected_candidate_id: str | None = None
    selected_score: float | None = None
    distance_m: float | None = None
    travel_time_s: float | None = None
    energy: float | None = None
    turns: int | None = None
    min_clearance_m: float | None = None
    planner_compute_ms: float | None = None
    end_to_end_latency_ms: float = Field(ge=0.0)
    model_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    tokens_available: bool = False
    provider_failures: int = Field(default=0, ge=0)
    judge_fallback_used: bool = False
    debate_rounds_executed: int = Field(default=0, ge=0)
    accepted_revisions: int = Field(default=0, ge=0)
    reused_initial_proposals: bool = False
    error_message: str | None = None


class MetricSummaryStats(RoboBaseModel):
    """Descriptive statistics over actual observed non-missing run metrics."""

    count: int = Field(ge=0)
    mean: float | None = None
    median: float | None = None
    stddev: float | None = None
    minimum: float | None = None
    maximum: float | None = None


class ModeAggregateStats(RoboBaseModel):
    """Aggregate metrics across all runs (including failed runs) for one mode."""

    mode: BenchmarkMode
    is_baseline: bool
    total_runs: int = Field(ge=0)
    successful_runs: int = Field(ge=0)
    degraded_runs: int = Field(ge=0)
    failed_runs: int = Field(ge=0)
    valid_candidate_rate: float = Field(ge=0.0, le=1.0)
    constraint_satisfaction_rate: float = Field(ge=0.0, le=1.0)
    judge_fallback_rate: float = Field(ge=0.0, le=1.0)
    score_stats: MetricSummaryStats
    distance_stats: MetricSummaryStats
    travel_time_stats: MetricSummaryStats
    energy_stats: MetricSummaryStats
    turns_stats: MetricSummaryStats
    clearance_stats: MetricSummaryStats
    planner_compute_stats: MetricSummaryStats
    latency_ms_stats: MetricSummaryStats
    model_calls_stats: MetricSummaryStats
    tool_calls_stats: MetricSummaryStats
    total_tokens_stats: MetricSummaryStats


class PairedComparison(RoboBaseModel):
    """Paired scenario/trial comparison between a baseline mode and treatment mode."""

    baseline_mode: BenchmarkMode
    treatment_mode: BenchmarkMode
    paired_trials: int = Field(ge=0)
    comparable_scored_pairs: int = Field(ge=0)
    mean_score_delta: float | None = None
    median_score_delta: float | None = None
    wins: int = Field(default=0, ge=0)
    losses: int = Field(default=0, ge=0)
    ties: int = Field(default=0, ge=0)
    mean_distance_delta_m: float | None = None
    mean_travel_time_delta_s: float | None = None
    mean_clearance_delta_m: float | None = None
    mean_latency_overhead_ms: float | None = None
    mean_model_call_overhead: float | None = None


class BenchmarkResult(RoboBaseModel):
    """Complete aggregated result of a benchmark experiment."""

    schema_version: int = 1
    benchmark_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    budget_policy: BenchmarkBudgetPolicy
    is_synthetic_fixture: bool = False
    manifest: dict[str, Any] = Field(default_factory=dict)
    runs: list[BenchmarkRunRecord] = Field(default_factory=list)
    aggregates_by_mode: dict[BenchmarkMode, ModeAggregateStats] = Field(default_factory=dict)
    paired_comparisons: list[PairedComparison] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime = Field(default_factory=utc_now)
    notes: list[str] = Field(default_factory=list)
