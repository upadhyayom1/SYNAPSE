"""Common Pydantic base models, enums, validators, and ID helpers."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

SchemaVersion = Literal[1]


def validate_finite_float(value: float) -> float:
    """Reject NaN and infinite floating-point values."""
    if not math.isfinite(value):
        raise ValueError("Numeric value must be finite (not NaN or infinity).")
    return float(value)


FiniteFloat = Annotated[float, AfterValidator(validate_finite_float)]
NonNegativeFloat = Annotated[float, Field(ge=0.0), AfterValidator(validate_finite_float)]
PositiveFloat = Annotated[float, Field(gt=0.0), AfterValidator(validate_finite_float)]


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def new_opaque_id(prefix: str = "id") -> str:
    """Generate a stable opaque identifier with a readable prefix."""
    clean_prefix = prefix.strip().rstrip("_") or "id"
    return f"{clean_prefix}_{uuid4().hex[:16]}"


new_id = new_opaque_id


def stable_digest(*parts: Any, length: int = 16) -> str:
    """Compute a deterministic SHA-256 hex digest from structured inputs."""
    canonical = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:length]


class RoboBaseModel(BaseModel):
    """Canonical Pydantic v2 base class with camelCase wire aliases and strict fields."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
        str_strip_whitespace=True,
        allow_inf_nan=False,
    )


CamelModel = RoboBaseModel


class FlexibleCamelModel(BaseModel):
    """Base model allowing forward-compatible extra fields for trace/metadata payloads."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="allow",
    )


class GridPoint(RoboBaseModel):
    """Zero-based grid coordinate ``[row, col]``."""

    row: int = Field(ge=0)
    col: int = Field(ge=0)

    def as_tuple(self) -> tuple[int, int]:
        """Return coordinate as a ``(row, col)`` tuple."""
        return (self.row, self.col)

    @classmethod
    def from_tuple(cls, point: tuple[int, int]) -> GridPoint:
        """Construct a ``GridPoint`` from a ``(row, col)`` tuple."""
        return cls(row=point[0], col=point[1])


class MovementMode(StrEnum):
    """Supported grid movement connectivity."""

    FOUR = "four"
    EIGHT = "eight"


class ObjectiveType(StrEnum):
    """Supported agent navigation optimization objectives."""

    SHORTEST_PATH = "shortest_path"
    SAFETY = "safety"
    LEAST_TURNS = "least_turns"
    FASTEST_TRAVEL = "fastest_travel"
    ENERGY_EFFICIENCY = "energy_efficiency"
    COMPUTATIONAL_EFFICIENCY = "computational_efficiency"
    BALANCED = "balanced"
    CUSTOM = "custom"


class PlannerType(StrEnum):
    """Supported navigation planning algorithms from the navigation registry."""

    BFS = "bfs"
    DIJKSTRA = "dijkstra"
    ASTAR = "astar"
    WEIGHTED_ASTAR = "weighted_astar"
    RISK_ASTAR = "risk_astar"
    MULTIOBJ_ASTAR = "multiobj_astar"
    DSTAR_LITE = "dstar_lite"


class DebatePhase(StrEnum):
    """Five execution phases supported by the reusable agent runtime."""

    PROPOSAL = "proposal"
    ARGUMENT = "argument"
    CHALLENGE = "challenge"
    REBUTTAL = "rebuttal"
    REFINEMENT = "refinement"


class ExecutionStatus(StrEnum):
    """Explicit outcome status returned by an agent phase execution."""

    SUCCESS = "success"
    NO_CANDIDATE = "no_candidate"
    INVALID_OUTPUT = "invalid_output"
    PROVIDER_ERROR = "provider_error"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CANCELLED = "cancelled"
