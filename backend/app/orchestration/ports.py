"""Dependency-injection ports for agent runtime, navigation, judge, events, and controls."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from app.schemas.agent import AgentPhaseRequest, AgentPhaseResult, ModelProfile, ResourceUsage
from app.schemas.debate import HumanInterventionRequest
from app.schemas.events import DebateEvent
from app.schemas.judge import JudgeRawDecision
from app.schemas.navigation import (
    EvaluatePathRequest,
    GeneratePathRequest,
    PathResult,
    VerificationResult,
)


@runtime_checkable
class AgentRuntime(Protocol):
    """Member 1 single-agent phase execution interface consumed by the LangGraph workflow."""

    async def execute(self, request: AgentPhaseRequest) -> AgentPhaseResult:
        """Execute one bounded phase invocation for a single configured agent."""
        ...


@runtime_checkable
class NavigationPort(Protocol):
    """Member 3 deterministic navigation and verification port."""

    async def generate(self, request: GeneratePathRequest) -> PathResult:
        """Generate and verify a candidate path for the requested objective/planner."""
        ...

    async def evaluate(self, request: EvaluatePathRequest) -> VerificationResult:
        """Verify an arbitrary path against frozen mission and robot constraints."""
        ...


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
    usage: ResourceUsage = field(default_factory=ResourceUsage)
    raw_text: str | None = None
    error: str | None = None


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
