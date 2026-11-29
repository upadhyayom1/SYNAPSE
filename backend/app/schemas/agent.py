"""Canonical Member 1 agent runtime, phase request, and result schemas (G0 baseline)."""

from __future__ import annotations

import math
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, field_validator

from app.schemas.common import CamelModel, utc_now
from app.schemas.evidence import Claim
from app.schemas.navigation import (
    Environment,
    MissionConfig,
    ObjectiveType,
    PathResult,
    PlannerType,
    RobotConfig,
    VerificationResult,
)


class DebatePhase(StrEnum):
    """Ordered lifecycle phases inside the RoboDebate LangGraph workflow."""

    INITIALIZE = "initialize"
    PROPOSAL = "proposal"
    BARRIER = "barrier"
    ARGUMENT = "argument"
    CHALLENGE = "challenge"
    REBUTTAL = "rebuttal"
    REFINEMENT = "refinement"
    ROUND_DECISION = "round_decision"
    EVALUATION = "evaluation"
    JUDGE = "judge"
    FINALIZE = "finalize"


class PhaseOutcome(StrEnum):
    """Typed outcome of a single agent phase invocation."""

    SUCCESS = "success"
    NO_CANDIDATE = "no_candidate"
    INVALID_OUTPUT = "invalid_output"
    PROVIDER_ERROR = "provider_error"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate_limited"


class ArgumentType(StrEnum):
    """Public debate message classifications."""

    ARGUMENT = "argument"
    CHALLENGE = "challenge"
    REBUTTAL = "rebuttal"
    COUNTERARGUMENT = "counterargument"
    CONCESSION = "concession"
    CLARIFICATION = "clarification"
    AGREEMENT = "agreement"


class RequestedAction(StrEnum):
    """Action requested by a debate message or challenge."""

    NONE = "none"
    DEFEND = "defend"
    CONCEDE = "concede"
    CLARIFY = "clarify"
    REFINE = "refine"
    VERIFY = "verify"
    REQUEST_ROUND = "request_round"


class ModelProfile(CamelModel):
    """Provider-agnostic LLM configuration excluding credentials."""

    provider: str = Field(default="groq", min_length=1)
    model_id: str = Field(default="openai/gpt-oss-120b", min_length=1)
    fallback_provider: str | None = None
    fallback_model_id: str | None = None
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=2048, ge=64, le=32768)
    timeout_s: float = Field(default=30.0, gt=0.0, le=300.0)
    seed: int | None = None

    @field_validator("temperature", "timeout_s")
    @classmethod
    def _ensure_finite(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Model profile numeric values must be finite.")
        return value


class AgentConfig(CamelModel):
    """Configuration for one competing navigation agent."""

    schema_version: int = 1
    agent_id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default="#2563EB", min_length=3, max_length=32)
    role_description: str = ""
    objective: ObjectiveType
    objective_params: dict[str, float] = Field(default_factory=dict)
    allowed_planners: list[PlannerType] = Field(
        default_factory=lambda: [PlannerType.ASTAR],
        min_length=1,
    )
    default_planner: PlannerType = PlannerType.ASTAR
    model_profile: ModelProfile = Field(default_factory=ModelProfile)

    @field_validator("objective_params")
    @classmethod
    def _validate_objective_params(cls, params: dict[str, float]) -> dict[str, float]:
        for key, value in params.items():
            if not math.isfinite(value) or value < 0.0:
                raise ValueError(f"objective_params['{key}'] must be finite and non-negative.")
        return params


class AgentProposal(CamelModel):
    """Submitted agent strategy and candidate reference."""

    proposal_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    candidate_id: str | None = None
    objective: ObjectiveType
    strategy_summary: str = Field(min_length=1)
    justification: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    parent_candidate_id: str | None = None
    infeasible_proven: bool = False
    environment_revision: int = Field(ge=1)
    created_at: datetime = Field(default_factory=utc_now)


class Argument(CamelModel):
    """Public structured argument, rebuttal, counterargument, or concession."""

    message_id: str = Field(min_length=1)
    round: int = Field(ge=0)
    phase: DebatePhase
    speaker_id: str = Field(min_length=1)
    type: ArgumentType
    target_agent_id: str | None = None
    target_candidate_id: str | None = None
    response_to: str | None = None
    summary: str = Field(min_length=1)
    claims: list[Claim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    requested_action: RequestedAction = RequestedAction.NONE
    environment_revision: int = Field(ge=1)
    status: Literal["accepted", "rejected", "quarantined"] = "accepted"
    rejection_reason: str | None = None
    sequence: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)


class ChallengeRecord(CamelModel):
    """Structured challenge targeted at a specific agent, candidate, or message."""

    challenge_id: str = Field(min_length=1)
    round: int = Field(ge=1)
    challenger_agent_id: str = Field(min_length=1)
    target_agent_id: str = Field(min_length=1)
    target_candidate_id: str | None = None
    target_message_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    explanation: str = Field(min_length=1)
    requested_action: RequestedAction = RequestedAction.DEFEND
    issue_signature: str = ""
    status: Literal["open", "addressed", "resolved", "conceded", "rejected"] = "open"
    response_message_id: str | None = None
    resolution_note: str | None = None
    environment_revision: int = Field(ge=1)
    created_at: datetime = Field(default_factory=utc_now)


class RoundRequest(CamelModel):
    """Advisory agent request to schedule an additional debate round."""

    request_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    round: int = Field(ge=1)
    issue_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    priority: Literal["low", "medium", "high"] = "medium"


class RefinementRequest(CamelModel):
    """Structured request to refine an existing candidate based on verified evidence."""

    request_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    round: int = Field(ge=1)
    parent_candidate_id: str = Field(min_length=1)
    challenge_ids: list[str] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    suggested_planner: PlannerType | None = None
    suggested_objective_params: dict[str, float] = Field(default_factory=dict)


class ResourceUsage(CamelModel):
    """Observed model/tool consumption without fabricating unavailable token usage."""

    model_calls: int = Field(default=0, ge=0)
    failed_model_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    failed_tool_calls: int = Field(default=0, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    tokens_available: bool = False
    latency_ms: float = Field(default=0.0, ge=0.0)
    actual_provider: str | None = None
    actual_model_id: str | None = None
    fallback_used: bool = False
    fallback_reason: str | None = None


class ToolExecutionRecord(CamelModel):
    """Sanitized public record of an agent tool invocation."""

    tool_call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    phase: DebatePhase
    agent_id: str = Field(min_length=1)
    status: Literal["success", "error", "denied"]
    sanitized_args: dict[str, Any] = Field(default_factory=dict)
    evidence_id: str | None = None
    candidate_id: str | None = None
    duration_ms: float = Field(default=0.0, ge=0.0)
    error_code: str | None = None
    error_message: str | None = None


class PhaseBudgetAllocation(CamelModel):
    """Budget assigned to a single agent phase invocation."""

    max_model_calls: int = Field(ge=0)
    max_tool_calls: int = Field(ge=0)
    max_tokens: int | None = Field(default=None, ge=1)
    timeout_s: float = Field(gt=0.0)


class AgentPhaseRequest(CamelModel):
    """Immutable view and budget sent by orchestration to Member 1's AgentRuntime."""

    session_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    round: int = Field(ge=0)
    phase: DebatePhase
    operation_id: str = Field(min_length=1)
    environment: Environment
    robot: RobotConfig
    mission: MissionConfig
    agent: AgentConfig
    visible_proposals: list[AgentProposal] = Field(default_factory=list)
    visible_candidates: dict[str, PathResult] = Field(default_factory=dict)
    visible_evidence: dict[str, VerificationResult] = Field(default_factory=dict)
    visible_messages: list[Argument] = Field(default_factory=list)
    visible_challenges: list[ChallengeRecord] = Field(default_factory=list)
    incoming_challenges: list[ChallengeRecord] = Field(default_factory=list)
    target_refinement: RefinementRequest | None = None
    identical_path_groups: list[list[str]] = Field(default_factory=list)
    comparative_critique_mode: bool = False
    allowed_tools: list[str] = Field(default_factory=list)
    budget: PhaseBudgetAllocation
    deadline_at: datetime


class AgentErrorInfo(CamelModel):
    """Sanitized failure descriptor returned by an agent invocation."""

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)


class AgentPhaseResult(CamelModel):
    """Typed phase output returned by Member 1's AgentRuntime."""

    operation_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    phase: DebatePhase
    round: int = Field(ge=0)
    outcome: PhaseOutcome
    proposal: AgentProposal | None = None
    messages: list[Argument] = Field(default_factory=list)
    challenges: list[ChallengeRecord] = Field(default_factory=list)
    new_candidates: list[PathResult] = Field(default_factory=list)
    new_evidence: list[VerificationResult] = Field(default_factory=list)
    refinement_requests: list[RefinementRequest] = Field(default_factory=list)
    round_requests: list[RoundRequest] = Field(default_factory=list)
    request_concession: bool = False
    usage: ResourceUsage = Field(default_factory=ResourceUsage)
    tool_records: list[ToolExecutionRecord] = Field(default_factory=list)
    error: AgentErrorInfo | None = None
    public_trace: list[dict[str, Any]] = Field(default_factory=list)
