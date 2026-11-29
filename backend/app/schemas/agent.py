"""Agent configuration, model profile, budget, usage, and safe error schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from .common import (
    DebatePhase,
    FiniteFloat,
    NonNegativeFloat,
    ObjectiveType,
    PlannerType,
    PositiveFloat,
    RoboBaseModel,
    SchemaVersion,
)

ProviderName = Literal["ollama", "groq", "gemini", "fake"]
FallbackProviderName = Literal["ollama", "groq", "gemini"]


class ModelProfile(RoboBaseModel):
    """Model provider configuration attached to an agent (no API keys)."""

    provider: ProviderName = "groq"
    model_id: str = Field(default="openai/gpt-oss-120b", min_length=1, max_length=128)
    fallback_provider: FallbackProviderName | None = None
    fallback_model_id: str | None = Field(default=None, max_length=128)
    temperature: FiniteFloat = Field(default=0.1, ge=0.0, le=1.5)
    seed: int | None = Field(default=None, ge=0)
    max_output_tokens: int = Field(default=2048, ge=64, le=32768)
    timeout_s: PositiveFloat = 30.0


class AgentConfig(RoboBaseModel):
    """User-configurable competing agent specification."""

    schema_version: SchemaVersion = 1
    agent_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default="#3b82f6", pattern=r"^#[0-9a-fA-F]{6}$")
    role_description: str = Field(default="", max_length=500)
    objective: ObjectiveType
    objective_params: dict[str, FiniteFloat] = Field(default_factory=dict)
    allowed_planners: list[PlannerType] = Field(
        default_factory=lambda: [
            PlannerType.ASTAR,
            PlannerType.DIJKSTRA,
            PlannerType.WEIGHTED_ASTAR,
            PlannerType.RISK_ASTAR,
            PlannerType.MULTIOBJ_ASTAR,
        ],
        min_length=1,
    )
    default_planner: PlannerType = PlannerType.ASTAR
    planner_params: dict[str, Any] = Field(default_factory=dict)
    model_profile: ModelProfile = Field(default_factory=ModelProfile)

    @model_validator(mode="after")
    def _ensure_default_planner_is_allowed(self) -> AgentConfig:
        if self.default_planner not in self.allowed_planners:
            raise ValueError(
                f"default_planner '{self.default_planner}' must be included in allowed_planners."
            )
        return self


class ExecutionBudget(RoboBaseModel):
    """Per-invocation bounded execution budget enforced by AgentRuntime."""

    max_model_calls: int = Field(default=6, ge=1, le=20)
    max_tool_calls: int = Field(default=8, ge=1, le=30)
    max_tokens: int = Field(default=16000, ge=256, le=200000)
    max_repair_attempts: int = Field(default=1, ge=0, le=3)
    deadline_utc: datetime | None = None


class UsageMetrics(RoboBaseModel):
    """Observed model and tool usage recorded for a single agent invocation."""

    model_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    latency_ms: NonNegativeFloat = 0.0
    actual_provider: str | None = Field(default=None, max_length=64)
    actual_model_id: str | None = Field(default=None, max_length=128)
    fallback_used: bool = False
    fallback_reason: str | None = Field(default=None, max_length=256)
    repair_attempts: int = Field(default=0, ge=0)

    @property
    def tokens_available(self) -> bool:
        """Return True iff provider returned at least one non-null token count."""
        return (
            self.total_tokens is not None
            or self.input_tokens is not None
            or self.output_tokens is not None
        )


class SafeAgentError(RoboBaseModel):
    """Sanitized, non-secret error payload safe for traces and API responses."""

    code: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=512)
    retryable: bool = False
    phase: DebatePhase | None = None
    details: dict[str, str | int | float | bool] = Field(default_factory=dict)
