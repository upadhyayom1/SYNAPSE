"""Canonical evidence and structured claim contracts (G0 shared schema)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field

from app.schemas.common import CamelModel, utc_now
from app.schemas.navigation import VerificationResult


class ClaimRelation(StrEnum):
    """Structured semantic relation asserted by a claim."""

    EQUALS = "equals"
    LESS_THAN = "less_than"
    GREATER_THAN = "greater_than"
    LESS_OR_EQUAL = "less_or_equal"
    GREATER_OR_EQUAL = "greater_or_equal"
    TRADE_OFF = "trade_off"
    CONSTRAINT_CHECK = "constraint_check"
    VIOLATION_REPORT = "violation_report"


class ClaimStatus(StrEnum):
    """Canonical validation status for an agent claim."""

    PENDING = "pending"
    VALIDATED = "validated"
    REJECTED = "rejected"
    QUARANTINED = "quarantined"


class Claim(CamelModel):
    """Structured evidence-linked assertion produced by an agent or judge."""

    claim_id: str = Field(min_length=1)
    candidate_id: str = Field(min_length=1)
    evidence_id: str = Field(min_length=1)
    metric_key: str = Field(min_length=1)
    value: float | int | bool | str
    unit: str = ""
    relation: ClaimRelation = ClaimRelation.EQUALS
    compared_candidate_id: str | None = None
    compared_evidence_id: str | None = None
    compared_value: float | int | bool | str | None = None
    explanation: str = Field(min_length=1)
    status: ClaimStatus = ClaimStatus.PENDING
    validation_note: str | None = None


class EvidenceRecord(CamelModel):
    """Canonical stored verification evidence item with operation provenance."""

    evidence_id: str = Field(min_length=1)
    candidate_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    environment_revision: int = Field(ge=1)
    verification: VerificationResult
    source_tool: Literal["generate_path", "evaluate_path"] = "generate_path"
    operation_id: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=utc_now)
