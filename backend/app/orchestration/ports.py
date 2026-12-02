"""Dependency-injection ports for agent runtime, navigation, judge, events, and controls."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from app.agents.ports import AgentRuntime, NavigationPort
from app.schemas.agent import ModelProfile, UsageMetrics
from app.schemas.events import DebateEvent
from app.schemas.judge import JudgeRawDecision
from app.schemas.navigation import (
    EnvironmentSummary,
    EvaluatePathRequest,
    GeneratePathRequest,
    MissionConstraints,
    PathResultAdapter,
    VerificationResultAdapter,
)
from app.schemas.orchestration import HumanInterventionRequest


class RecordingNavigationPort:
    """
    Transparent wrapper around Member 1/3 NavigationPort that records generated paths
    and verification results by candidate_id / evidence_id during a debate run.

    This bridges Member 1's BoundedAgentRuntime (which returns candidate_ids and
    evidence_ids in proposal traces) without modifying Member 1's agent runtime code.
    """

    def __init__(self, inner: NavigationPort) -> None:
        self._inner = inner
        self._lock = asyncio.Lock()
        self._candidates: dict[str, PathResultAdapter] = {}
        self._verifications: dict[str, VerificationResultAdapter] = {}
        self._agent_candidates: dict[str, list[str]] = {}

    @property
    def inner(self) -> NavigationPort:
        """Return the wrapped NavigationPort implementation."""
        return self._inner

    async def get_environment_summary(
        self,
        session_id: str,
        environment_revision: int,
    ) -> EnvironmentSummary:
        """Forward environment summary lookup."""
        return await self._inner.get_environment_summary(session_id, environment_revision)

    async def get_mission_constraints(
        self,
        session_id: str,
        environment_revision: int,
    ) -> MissionConstraints:
        """Forward mission constraints lookup."""
        return await self._inner.get_mission_constraints(session_id, environment_revision)

    async def generate(self, request: GeneratePathRequest) -> PathResultAdapter:
        """Forward path generation and cache returned PathResultAdapter and verification."""
        result = await self._inner.generate(request)
        async with self._lock:
            self._candidates[result.candidate_id] = result
            self._agent_candidates.setdefault(result.agent_id, []).append(result.candidate_id)
            if result.verification is not None:
                self._verifications[result.verification.evidence_id] = result.verification
        return result

    async def evaluate(self, request: EvaluatePathRequest) -> VerificationResultAdapter:
        """Forward path verification and cache returned VerificationResultAdapter."""
        verification = await self._inner.evaluate(request)
        async with self._lock:
            self._verifications[verification.evidence_id] = verification
        return verification

    def get_candidate(self, candidate_id: str) -> PathResultAdapter | None:
        """Retrieve a recorded PathResultAdapter by candidate_id."""
        return self._candidates.get(candidate_id)

    def get_verification(self, evidence_id: str) -> VerificationResultAdapter | None:
        """Retrieve a recorded VerificationResultAdapter by evidence_id."""
        return self._verifications.get(evidence_id)

    def latest_candidate_for_agent(self, agent_id: str) -> PathResultAdapter | None:
        """Return the most recently generated PathResultAdapter for `agent_id`."""
        ids = self._agent_candidates.get(agent_id)
        if not ids:
            return None
        return self._candidates.get(ids[-1])

    def all_candidates(self) -> dict[str, PathResultAdapter]:
        """Return a shallow snapshot of all recorded candidates."""
        return dict(self._candidates)

    def all_verifications(self) -> dict[str, VerificationResultAdapter]:
        """Return a shallow snapshot of all recorded verifications."""
        return dict(self._verifications)

    def record_external_candidate(self, candidate: PathResultAdapter) -> None:
        """Record an already-verified PathResultAdapter (used for frozen benchmark replay)."""
        self._candidates[candidate.candidate_id] = candidate
        self._agent_candidates.setdefault(candidate.agent_id, []).append(candidate.candidate_id)
        if candidate.verification is not None:
            self._verifications[candidate.verification.evidence_id] = candidate.verification


@runtime_checkable
class EventSink(Protocol):
    """Transport-independent event publishing interface implemented by platform layer."""

    async def publish(self, event: DebateEvent) -> Any:
        """Publish a canonical execution event envelope."""
        ...


@runtime_checkable
class ControlPort(Protocol):
    """Cooperative execution control interface checked at safe graph boundaries."""

    async def is_cancelled(self, session_id: str, attempt: int) -> bool:
        """Return True if execution cancellation has been requested."""
        ...

    async def is_paused(self, session_id: str, attempt: int) -> bool:
        """Return True if execution pause has been requested."""
        ...

    async def wait_if_paused(
        self,
        session_id: str,
        attempt: int,
        timeout_s: float | None = None,
    ) -> bool:
        """Wait while paused until resumed (True) or cancelled/timed out (False)."""
        ...

    async def poll_interventions(
        self,
        session_id: str,
        attempt: int,
    ) -> list[HumanInterventionRequest]:
        """Drain any newly submitted validated human intervention requests."""
        ...


@dataclass(slots=True)
class JudgeModelCallResult:
    """Structured result returned by a JudgeModelPort invocation."""

    decision: JudgeRawDecision | None
    usage: UsageMetrics = field(default_factory=UsageMetrics)
    failed_model_calls: int = 0
    raw_text: str | None = None
    error: str | None = None
    retry_after_s: float | None = None


@runtime_checkable
class JudgeModelPort(Protocol):
    """Abstract model adapter for the separate AI Judge evaluator."""

    async def evaluate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model_profile: ModelProfile,
        timeout_s: float,
    ) -> JudgeModelCallResult:
        """Invoke the judge model to produce a structured JudgeRawDecision."""
        ...


class NoOpEventSink:
    """Default event sink that safely ignores events when none is supplied."""

    async def publish(self, event: DebateEvent) -> None:
        return None


class InProcessControlPort:
    """Thread/asyncio-safe cooperative control port for standalone and worker execution."""

    def __init__(self) -> None:
        self._cancelled: bool = False
        self._paused: bool = False
        self._resume_event = asyncio.Event()
        self._resume_event.set()
        self._interventions: list[HumanInterventionRequest] = []
        self._lock = asyncio.Lock()

    def request_cancel(self) -> None:
        """Request cooperative cancellation and unblock any pause wait."""
        self._cancelled = True
        self._paused = False
        self._resume_event.set()

    def request_pause(self) -> None:
        """Request cooperative pause at the next safe graph boundary."""
        if not self._cancelled:
            self._paused = True
            self._resume_event.clear()

    def request_resume(self) -> None:
        """Resume a paused execution."""
        self._paused = False
        self._resume_event.set()

    async def submit_intervention(self, request: HumanInterventionRequest) -> None:
        """Queue a human-in-the-loop intervention for processing at the next boundary."""
        async with self._lock:
            self._interventions.append(request)

    async def is_cancelled(self, session_id: str, attempt: int) -> bool:
        return self._cancelled

    async def is_paused(self, session_id: str, attempt: int) -> bool:
        return self._paused

    async def wait_if_paused(
        self,
        session_id: str,
        attempt: int,
        timeout_s: float | None = None,
    ) -> bool:
        if self._cancelled:
            return False
        if not self._paused:
            return True
        if timeout_s is None:
            await self._resume_event.wait()
            return not self._cancelled
        try:
            await asyncio.wait_for(self._resume_event.wait(), timeout=timeout_s)
        except TimeoutError:
            return False
        return not self._cancelled

    async def poll_interventions(
        self,
        session_id: str,
        attempt: int,
    ) -> list[HumanInterventionRequest]:
        async with self._lock:
            drained = list(self._interventions)
            self._interventions.clear()
            return drained


__all__ = [
    "AgentRuntime",
    "ControlPort",
    "EventSink",
    "InProcessControlPort",
    "JudgeModelCallResult",
    "JudgeModelPort",
    "NavigationPort",
    "NoOpEventSink",
    "RecordingNavigationPort",
]
