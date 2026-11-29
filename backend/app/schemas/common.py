"""Shared Pydantic schema base classes and deterministic ID utilities."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """Generate a prefixed opaque unique identifier."""
    return f"{prefix}_{uuid4().hex[:16]}"


def stable_digest(*parts: Any, length: int = 16) -> str:
    """Compute a deterministic SHA-256 hex digest from structured inputs."""
    canonical = json.dumps(parts, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:length]


class CamelModel(BaseModel):
    """Base model using internal snake_case and camelCase JSON wire aliases."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
    )


class FlexibleCamelModel(BaseModel):
    """Base model allowing forward-compatible extra fields for trace/metadata payloads."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="allow",
    )
