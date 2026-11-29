"""Canonical execution event envelope matching AGENTS.md Section 11."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from app.schemas.common import CamelModel, utc_now


class DebateEventType(StrEnum):
    """Supported execution event types emitted by the debate engine."""

    DEBATE_INITIALIZED = "debate.initialized"
    DEBATE_STARTED = "debate.started"
    AGENT_STARTED = "agent.started"
    AGENT_FAILED = "agent.failed"
    TOOL_CALLED = "tool.called"
    TOOL_COMPLETED = "tool.completed"
    PROPOSAL_RECEIVED = "proposal.received"
    PATH_GENERATED = "path.generated"
    PATH_VERIFIED = "path.verified"
    ROUND_STARTED = "round.started"
    ROUND_COMPLETED = "round.completed"
    ARGUMENT_COMPLETED = "argument.completed"
    CHALLENGE_CREATED = "challenge.created"
    REBUTTAL_COMPLETED = "rebuttal.completed"
    PROPOSAL_REVISED = "proposal.revised"
    JUDGE_STARTED = "judge.started"
    JUDGE_VERDICT = "judge.verdict"
    DEBATE_PAUSED = "debate.paused"
    DEBATE_RESUMED = "debate.resumed"
    CANCELLATION_DETECTED = "execution.cancellation_detected"
    EXECUTION_FAILED = "execution.failed"
    INTERVENTION_RECEIVED = "intervention.received"
    INTERVENTION_RESOLVED = "intervention.resolved"


PLATFORM_EVENT_TYPES = frozenset(
    {
        "session.created",
        "execution.command_accepted",
        "execution.claimed",
        "execution.paused",
        "execution.recovered_incomplete",
        "archive.finalizing",
        "archive.pending",
        "debate.completed",
        "debate.cancelled",
        "debate.failed",
        "benchmark.completed",
        "benchmark.cancelled",
        "benchmark.failed",
    }
)


class DebateEvent(CamelModel):
    """Canonical transport-independent execution event envelope."""

    v: int = 1
    event_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    attempt: int = Field(ge=1)
    environment_revision: int = Field(ge=1)
    type: str = Field(min_length=1)
    timestamp: datetime = Field(default_factory=utc_now)
    round: int = Field(default=0, ge=0)
    agent_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
