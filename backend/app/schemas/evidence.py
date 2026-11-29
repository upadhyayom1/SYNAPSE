"""Canonical evidence storage records wrapping Member 3 verification adapters."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field

from app.schemas.common import RoboBaseModel, utc_now
from app.schemas.navigation import VerificationResultAdapter


class ClaimStatus(StrEnum):
    """Canonical validation status for an agent claim."""

    PENDING = "pending"
    VALIDATED = "validated"
    REJECTED = "rejected"
    QUARANTINED = "quarantined"


class EvidenceRecord(RoboBaseModel):
    """Canonical stored verification evidence item with operation provenance."""

    evidence_id: str = Field(min_length=1)
    candidate_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    environment_revision: int = Field(ge=1)
    verification: VerificationResultAdapter
    source_tool: Literal["generate_path", "evaluate_path"] = "generate_path"
    operation_id: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=utc_now)
