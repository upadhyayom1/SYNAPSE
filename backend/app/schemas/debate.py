"""Debate proposals, arguments, claims, evidence links, and AgentRuntime IO contracts."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from .agent import AgentConfig, ExecutionBudget, SafeAgentError, UsageMetrics
from .common import (
    DebatePhase,
    ExecutionStatus,
    FiniteFloat,
    ObjectiveType,
    PlannerType,
    RoboBaseModel,
    SchemaVersion,
    new_opaque_id,
)
from .navigation import (
    EnvironmentSummary,
    MissionConstraints,
    PathResultAdapter,
    VerificationResultAdapter,
)
from .trace import AgentExecutionTrace


class ArgumentType(StrEnum):
    """Structured message categories exchanged during debate phases."""

    ARGUMENT = "argument"
    CHALLENGE = "challenge"
    REBUTTAL = "rebuttal"
    CONCESSION = "concession"
    REFINEMENT_NOTE = "refinement_note"


class RequestedAction(StrEnum):
    """Explicit follow-up action requested by a debate message."""

    NONE = "none"
    REQUEST_REBUTTAL = "request_rebuttal"
    REQUEST_REFINEMENT = "request_refinement"
    REQUEST_ROUND = "request_round"
    CONCEDE = "concede"


class EvidenceReference(RoboBaseModel):
    """Verified simulation/tool evidence anchor that claims must reference."""

    evidence_id: str = Field(min_length=1, max_length=128)
    candidate_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    environment_revision: int = Field(ge=1)
    source_tool: str = Field(min_length=1, max_length=64)
    metric_name: str | None = Field(default=None, max_length=64)
    observed_value: FiniteFloat | None = None
    unit: str | None = Field(default=None, max_length=32)


class Claim(RoboBaseModel):
    """Structured factual or numerical assertion linked to deterministic evidence."""

    claim_id: str = Field(
        default_factory=lambda: new_opaque_id("clm"),
        min_length=1,
        max_length=128,
    )
    target_candidate_id: str = Field(min_length=1, max_length=128)
    environment_revision: int = Field(ge=1)
    metric_name: str = Field(min_length=1, max_length=64)
    claimed_value: FiniteFloat | None = None
    unit: str | None = Field(default=None, max_length=32)
    statement: str = Field(min_length=1, max_length=600)
    evidence_id: str = Field(min_length=1, max_length=128)
    verified: bool | None = None
    rejection_reason: str | None = Field(default=None, max_length=256)


class AgentProposal(RoboBaseModel):
    """Structured navigation proposal submitted by an agent in Phase 1 (or revised)."""

    schema_version: SchemaVersion = 1
    proposal_id: str = Field(
        default_factory=lambda: new_opaque_id("prop"),
        min_length=1,
        max_length=128,
    )
    session_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    agent_name: str = Field(min_length=1, max_length=80)
    objective: ObjectiveType
    candidate_id: str = Field(min_length=1, max_length=128)
    revision: int = Field(default=1, ge=1)
    parent_candidate_id: str | None = Field(default=None, max_length=128)
    environment_revision: int = Field(ge=1)
    algorithm: PlannerType
    strategy_summary: str = Field(min_length=1, max_length=600)
    justification: str = Field(min_length=1, max_length=1500)
    claims: list[Claim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    uncertainty_notes: str = Field(default="", max_length=600)


class Argument(RoboBaseModel):
    """Public debate message produced during argument, challenge, rebuttal, or refinement."""

    schema_version: SchemaVersion = 1
    message_id: str = Field(
        default_factory=lambda: new_opaque_id("msg"),
        min_length=1,
        max_length=128,
    )
    session_id: str = Field(min_length=1, max_length=128)
    round_number: int = Field(ge=1, le=20)
    phase: DebatePhase
    speaker_id: str = Field(min_length=1, max_length=128)
    speaker_name: str = Field(min_length=1, max_length=80)
    argument_type: ArgumentType
    target_agent_id: str | None = Field(default=None, max_length=128)
    target_candidate_id: str | None = Field(default=None, max_length=128)
    response_to_message_id: str | None = Field(default=None, max_length=128)
    summary: str = Field(min_length=1, max_length=1500)
    claims: list[Claim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    requested_action: RequestedAction = RequestedAction.NONE
    uncertainty_notes: str = Field(default="", max_length=600)


class RoundRequest(RoboBaseModel):
    """Structured request for an additional debate round or rebuttal."""

    request_id: str = Field(
        default_factory=lambda: new_opaque_id("rreq"),
        min_length=1,
        max_length=128,
    )
    agent_id: str = Field(min_length=1, max_length=128)
    round_number: int = Field(ge=1, le=20)
    reason: str = Field(min_length=1, max_length=600)
    target_candidate_id: str = Field(min_length=1, max_length=128)
    evidence_ids: list[str] = Field(default_factory=list)


class AgentPhaseRequest(RoboBaseModel):
    """Input contract passed from Member 2's LangGraph orchestrator to AgentRuntime."""

    schema_version: SchemaVersion = 1
    operation_id: str = Field(
        default_factory=lambda: new_opaque_id("op"),
        min_length=1,
        max_length=128,
    )
    session_id: str = Field(min_length=1, max_length=128)
    attempt: int = Field(default=1, ge=1)
    round_number: int = Field(default=1, ge=0, le=20)
    phase: DebatePhase
    environment_revision: int = Field(ge=1)
    agent_config: AgentConfig
    environment_summary: EnvironmentSummary | None = None
    mission_constraints: MissionConstraints | None = None
    own_proposal: AgentProposal | None = None
    own_candidates: list[PathResultAdapter] = Field(default_factory=list)
    public_proposals: list[AgentProposal] = Field(default_factory=list)
    public_candidates: list[PathResultAdapter] = Field(default_factory=list)
    incoming_challenges: list[Argument] = Field(default_factory=list)
    evidence_catalog: dict[str, VerificationResultAdapter] = Field(default_factory=dict)
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)
    cancelled: bool = False


class AgentPhaseResult(RoboBaseModel):
    """Output contract returned by AgentRuntime to Member 2's LangGraph orchestrator."""

    schema_version: SchemaVersion = 1
    operation_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    phase: DebatePhase
    round_number: int = Field(ge=0, le=20)
    status: ExecutionStatus
    proposal: AgentProposal | None = None
    argument: Argument | None = None
    refined_candidate: PathResultAdapter | None = None
    round_request: RoundRequest | None = None
    candidate_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    public_explanation: str = Field(default="", max_length=2000)
    trace: AgentExecutionTrace
    usage: UsageMetrics = Field(default_factory=UsageMetrics)
    error: SafeAgentError | None = None
