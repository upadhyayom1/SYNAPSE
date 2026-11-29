"""Dependency-injection port interfaces decoupling Member 1 from Members 2 and 3."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.schemas.debate import AgentPhaseRequest, AgentPhaseResult
from app.schemas.navigation import (
    EnvironmentSummary,
    EvaluatePathRequest,
    GeneratePathRequest,
    MissionConstraints,
    PathResultAdapter,
    VerificationResultAdapter,
)


@runtime_checkable
class NavigationPort(Protocol):
    """Port interface wrapping Member 3's navigation and verification engine."""

    async def get_environment_summary(
        self,
        session_id: str,
        environment_revision: int,
    ) -> EnvironmentSummary:
        """Return a bounded summary of the frozen environment revision."""
        ...

    async def get_mission_constraints(
        self,
        session_id: str,
        environment_revision: int,
    ) -> MissionConstraints:
        """Return hard mission and robot constraints for the frozen revision."""
        ...

    async def generate(self, request: GeneratePathRequest) -> PathResultAdapter:
        """Generate and deterministically verify a navigation path candidate."""
        ...

    async def evaluate(self, request: EvaluatePathRequest) -> VerificationResultAdapter:
        """Independently verify and compute authoritative metrics for a path."""
        ...


@runtime_checkable
class AgentRuntime(Protocol):
    """Port interface exposed to Member 2's LangGraph orchestrator."""

    async def execute(self, request: AgentPhaseRequest) -> AgentPhaseResult:
        """Execute one bounded debate phase for a single configured agent."""
        ...
