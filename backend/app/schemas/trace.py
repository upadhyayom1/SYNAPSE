"""Public trace and tool-call audit schemas returned by AgentRuntime."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .agent import SafeAgentError, UsageMetrics
from .common import (
    DebatePhase,
    ExecutionStatus,
    NonNegativeFloat,
    RoboBaseModel,
    SchemaVersion,
    utc_now,
)


class ToolCallRecord(RoboBaseModel):
    """Auditable record of a single tool invocation inside an agent runtime turn."""

    tool_call_id: str = Field(min_length=1, max_length=128)
    tool_name: str = Field(min_length=1, max_length=64)
    phase: DebatePhase
    status: Literal["ok", "rejected", "error", "duplicate_skipped"]
    sanitized_args: dict[str, Any] = Field(default_factory=dict)
    output_summary: str = Field(default="", max_length=512)
    candidate_id: str | None = Field(default=None, max_length=128)
    evidence_id: str | None = Field(default=None, max_length=128)
    duration_ms: NonNegativeFloat = 0.0
    error_code: str | None = Field(default=None, max_length=64)


class RejectedClaimRecord(RoboBaseModel):
    """Details of an unsupported, stale, or numerically inconsistent claim."""

    claim_id: str = Field(min_length=1, max_length=128)
    reason_code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=512)


class AgentExecutionTrace(RoboBaseModel):
    """Complete public, non-secret audit trace for one AgentRuntime.execute call."""

    schema_version: SchemaVersion = 1
    operation_id: str = Field(min_length=1, max_length=128)
    session_id: str = Field(min_length=1, max_length=128)
    agent_id: str = Field(min_length=1, max_length=128)
    phase: DebatePhase
    round_number: int = Field(ge=0, le=20)
    status: ExecutionStatus
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime = Field(default_factory=utc_now)
    duration_ms: NonNegativeFloat = 0.0
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    candidate_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    rejected_claims: list[RejectedClaimRecord] = Field(default_factory=list)
    public_explanation: str = Field(default="", max_length=2000)
    usage: UsageMetrics = Field(default_factory=UsageMetrics)
    error: SafeAgentError | None = None
