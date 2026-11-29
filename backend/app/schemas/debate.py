"""Member 2 canonical debate configuration, state, round, and result schemas."""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.schemas.agent import (
    AgentConfig,
    AgentProposal,
    Argument,
    ChallengeRecord,
    DebatePhase,
    PhaseOutcome,
    RefinementRequest,
    RoundRequest,
    ToolExecutionRecord,
)
from app.schemas.common import CamelModel, utc_now
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import JudgeConfig, JudgeVerdict, build_scenario_anchors
from app.schemas.navigation import Environment, MissionConfig, PathResult, RobotConfig


class ExecutionStatus(StrEnum):
    """Canonical lifecycle status of a debate engine execution."""

    INITIALIZED = "initialized"
    RUNNING = "running"
    PAUSED = "paused"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    COMPLETED_DEGRADED = "completed_degraded"
    FAILED = "failed"


class StopReason(StrEnum):
    """Explicit deterministic stop reasons terminating the debate loop."""

    CONSENSUS = "consensus"
    NO_MATERIAL_IMPROVEMENT = "no_material_improvement"
    MAX_ROUNDS_REACHED = "max_rounds_reached"
    BUDGET_EXHAUSTED = "budget_exhausted"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    CANCELLED = "cancelled"
    INSUFFICIENT_PROPOSALS = "insufficient_proposals"
    REBUTTAL_FAILED = "rebuttal_failed"
    NO_ELIGIBLE_CANDIDATES = "no_eligible_candidates"
    FATAL_ERROR = "fatal_error"
    BASELINE_COMPLETED = "baseline_completed"


class ExperimentMode(StrEnum):
    """Distinguishes full competitive debate from baseline experiment arms."""

    COMPETITIVE_DEBATE = "competitive_debate"
    SINGLE_AGENT_BASELINE = "single_agent_baseline"
    MULTI_AGENT_NO_DEBATE = "multi_agent_no_debate"


class ExecutionBudgets(CamelModel):
    """Execution limits enforced before and during parallel/adaptive orchestration."""

    max_rounds: int = Field(default=3, ge=1, le=5)
    min_agents: int = Field(default=2, ge=2, le=8)
    max_agents: int = Field(default=8, ge=2, le=8)
    max_total_model_calls: int = Field(default=60, ge=1)
    max_total_tool_calls: int = Field(default=120, ge=0)
    max_agent_model_calls: int = Field(default=15, ge=1)
    max_agent_tool_calls: int = Field(default=30, ge=0)
    max_total_tokens: int | None = Field(default=None, ge=1)
    max_duration_s: float = Field(default=180.0, gt=0.0)
    max_concurrent_agents: int = Field(default=4, ge=1, le=16)
    max_judge_calls: int = Field(default=2, ge=1, le=5)
    max_refinement_attempts: int = Field(default=6, ge=0)
    max_agent_refinements: int = Field(default=2, ge=0)
    max_provider_retries: int = Field(default=2, ge=0)
    per_call_timeout_s: float = Field(default=30.0, gt=0.0)
    min_improvement_score_delta: float = Field(default=0.5, ge=0.0)
    require_rebuttal_round: bool = True
    allow_single_agent_mode: bool = False

    @field_validator("max_duration_s", "per_call_timeout_s", "min_improvement_score_delta")
    @classmethod
    def _ensure_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Budget duration and delta thresholds must be finite.")
        return value

    @model_validator(mode="after")
    def _validate_bounds(self) -> ExecutionBudgets:
        if self.min_agents > self.max_agents:
            raise ValueError("min_agents cannot exceed max_agents.")
        if self.max_agent_model_calls > self.max_total_model_calls:
            raise ValueError("max_agent_model_calls cannot exceed max_total_model_calls.")
        if self.max_agent_tool_calls > self.max_total_tool_calls:
            raise ValueError("max_agent_tool_calls cannot exceed max_total_tool_calls.")
        return self


class AgentFailureRecord(CamelModel):
    """Structured record of an agent or subsystem failure during execution."""

    failure_id: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    phase: DebatePhase
    round: int = Field(ge=0)
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    outcome: PhaseOutcome
    occurred_at: datetime = Field(default_factory=utc_now)


class HumanInterventionType(StrEnum):
    """Supported P2 human-in-the-loop graph intervention commands."""

    CHALLENGE = "challenge"
    REQUEST_EVIDENCE = "request_evidence"
    REQUEST_ROUND = "request_round"
    REQUEST_CLARIFICATION = "request_clarification"
    SELECT_ELIGIBLE_CANDIDATE = "select_eligible_candidate"


class HumanInterventionRequest(CamelModel):
    """Typed user intervention submitted to the debate via ControlPort."""

    intervention_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    type: HumanInterventionType
    target_agent_id: str | None = None
    target_candidate_id: str | None = None
    target_message_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=utc_now)


class HumanInterventionRecord(CamelModel):
    """Audit record documenting validation and handling of a user intervention."""

    intervention_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    type: HumanInterventionType
    target_agent_id: str | None = None
    target_candidate_id: str | None = None
    target_message_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    status: Literal["accepted", "rejected", "deferred"]
    resolution_note: str = ""
    round: int = Field(default=0, ge=0)
    resolved_at: datetime = Field(default_factory=utc_now)


class DebateRound(CamelModel):
    """Structured summary of one completed or active debate round."""

    round: int = Field(ge=1)
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None
    argument_message_ids: list[str] = Field(default_factory=list)
    challenge_ids: list[str] = Field(default_factory=list)
    rebuttal_message_ids: list[str] = Field(default_factory=list)
    refined_candidate_ids: list[str] = Field(default_factory=list)
    open_issues_count: int = Field(default=0, ge=0)
    resolved_issues_count: int = Field(default=0, ge=0)
    continue_decision: bool = False
    decision_reason: str = ""


class OperationReservation(CamelModel):
    """Reserved per-operation call and refinement quotas prior to parallel execution."""

    agent_id: str = Field(min_length=1)
    model_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    refinements: int = Field(default=0, ge=0)


class BudgetLedger(CamelModel):
    """Tracks reserved vs actual reconciled usage across the session."""

    reserved_model_calls: int = Field(default=0, ge=0)
    reserved_tool_calls: int = Field(default=0, ge=0)
    reserved_refinements: int = Field(default=0, ge=0)
    consumed_model_calls: int = Field(default=0, ge=0)
    failed_model_calls: int = Field(default=0, ge=0)
    consumed_tool_calls: int = Field(default=0, ge=0)
    failed_tool_calls: int = Field(default=0, ge=0)
    consumed_judge_calls: int = Field(default=0, ge=0)
    consumed_refinements: int = Field(default=0, ge=0)
    consumed_input_tokens: int | None = None
    consumed_output_tokens: int | None = None
    consumed_total_tokens: int | None = None
    tokens_available: bool = False
    agent_model_calls: dict[str, int] = Field(default_factory=dict)
    agent_tool_calls: dict[str, int] = Field(default_factory=dict)
    agent_refinements: dict[str, int] = Field(default_factory=dict)
    reconciled_operations: list[str] = Field(default_factory=list)
    active_reservations: dict[str, OperationReservation] = Field(default_factory=dict)


class DebateConfig(CamelModel):
    """Complete immutable configuration for a single RoboDebate execution."""

    schema_version: int = 1
    session_id: str = Field(min_length=1)
    attempt: int = Field(default=1, ge=1)
    environment: Environment
    robot: RobotConfig
    mission: MissionConfig
    agents: list[AgentConfig] = Field(min_length=1)
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    budgets: ExecutionBudgets = Field(default_factory=ExecutionBudgets)
    seed: int | None = None
    bypass_debate: bool = False
    experiment_mode: ExperimentMode = ExperimentMode.COMPETITIVE_DEBATE
    pause_mode: Literal["wait", "interrupt"] = "wait"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_debate_config(self) -> DebateConfig:
        if self.mission.environment_revision != self.environment.revision:
            raise ValueError(
                f"MissionConfig.environment_revision ({self.mission.environment_revision}) "
                f"must match Environment.revision ({self.environment.revision})."
            )

        agent_ids = [agent.agent_id for agent in self.agents]
        if len(set(agent_ids)) != len(agent_ids):
            raise ValueError("All configured agents must have unique agent_id values.")

        for agent in self.agents:
            if agent.default_planner not in agent.allowed_planners:
                raise ValueError(
                    f"Agent '{agent.agent_id}' default_planner '{agent.default_planner}' "
                    "is not in allowed_planners."
                )

        if self.experiment_mode == ExperimentMode.SINGLE_AGENT_BASELINE:
            if not (self.bypass_debate and self.budgets.allow_single_agent_mode):
                raise ValueError(
                    "single_agent_baseline requires bypass_debate=True and "
                    "budgets.allow_single_agent_mode=True."
                )
            if len(self.agents) != 1:
                raise ValueError("single_agent_baseline requires exactly 1 agent.")
        elif self.experiment_mode == ExperimentMode.MULTI_AGENT_NO_DEBATE:
            if not self.bypass_debate:
                raise ValueError("multi_agent_no_debate requires bypass_debate=True.")
            if not (self.budgets.min_agents <= len(self.agents) <= self.budgets.max_agents):
                raise ValueError(
                    f"Agent count {len(self.agents)} must be within "
                    f"[{self.budgets.min_agents}, {self.budgets.max_agents}]."
                )
        else:
            if self.bypass_debate:
                raise ValueError("competitive_debate cannot set bypass_debate=True.")
            if not (self.budgets.min_agents <= len(self.agents) <= self.budgets.max_agents):
                raise ValueError(
                    f"Agent count {len(self.agents)} must be within "
                    f"[{self.budgets.min_agents}, {self.budgets.max_agents}]."
                )

        if not self.judge.anchors:
            default_anchors = build_scenario_anchors(
                self.environment,
                self.robot,
                self.mission,
            )
            object.__setattr__(
                self,
                "judge",
                self.judge.model_copy(update={"anchors": default_anchors}),
            )

        return self


class DebateState(CamelModel):
    """Canonical strongly-typed projection of a debate's full serializable state."""

    schema_version: int = 1
    session_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    environment_revision: int = Field(ge=1)
    config: DebateConfig
    phase: DebatePhase = DebatePhase.INITIALIZE
    round: int = Field(default=0, ge=0)
    status: ExecutionStatus = ExecutionStatus.INITIALIZED
    stop_reason: StopReason | None = None
    initial_proposals: dict[str, AgentProposal] = Field(default_factory=dict)
    candidates: dict[str, PathResult] = Field(default_factory=dict)
    evidence: dict[str, EvidenceRecord] = Field(default_factory=dict)
    messages: list[Argument] = Field(default_factory=list)
    challenges: dict[str, ChallengeRecord] = Field(default_factory=dict)
    round_requests: list[RoundRequest] = Field(default_factory=list)
    refinement_requests: list[RefinementRequest] = Field(default_factory=list)
    tool_records: list[ToolExecutionRecord] = Field(default_factory=list)
    rounds: list[DebateRound] = Field(default_factory=list)
    budget_ledger: BudgetLedger = Field(default_factory=BudgetLedger)
    failures: list[AgentFailureRecord] = Field(default_factory=list)
    interventions: list[HumanInterventionRecord] = Field(default_factory=list)
    rebuttal_satisfied: bool = False
    is_degraded: bool = False
    degraded_reasons: list[str] = Field(default_factory=list)
    verdict: JudgeVerdict | None = None
    started_at: datetime = Field(default_factory=utc_now)
    deadline_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None


class DebateResult(CamelModel):
    """Complete serializable output returned by run_debate and resume_debate."""

    schema_version: int = 1
    session_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    environment_revision: int = Field(ge=1)
    experiment_mode: ExperimentMode
    is_baseline: bool = False
    config: DebateConfig
    status: ExecutionStatus
    stop_reason: StopReason
    is_degraded: bool = False
    degraded_reasons: list[str] = Field(default_factory=list)
    rebuttal_satisfied: bool = False
    initial_proposals: dict[str, AgentProposal] = Field(default_factory=dict)
    refined_candidates: list[PathResult] = Field(default_factory=list)
    candidates: dict[str, PathResult] = Field(default_factory=dict)
    evidence: dict[str, EvidenceRecord] = Field(default_factory=dict)
    messages: list[Argument] = Field(default_factory=list)
    challenges: list[ChallengeRecord] = Field(default_factory=list)
    rounds: list[DebateRound] = Field(default_factory=list)
    verdict: JudgeVerdict | None = None
    selected_candidate_id: str | None = None
    budget_ledger: BudgetLedger = Field(default_factory=BudgetLedger)
    failures: list[AgentFailureRecord] = Field(default_factory=list)
    interventions: list[HumanInterventionRecord] = Field(default_factory=list)
    tool_records: list[ToolExecutionRecord] = Field(default_factory=list)
    duration_ms: float = Field(default=0.0, ge=0.0)
    started_at: datetime
    completed_at: datetime
    checkpoint_thread_id: str | None = None
    resumable: bool = False
    event_delivery_degraded: bool = False
    notes: list[str] = Field(default_factory=list)
