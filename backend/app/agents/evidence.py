"""Evidence reference, candidate ownership, metric unit, and numerical claim validator."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.schemas.common import DebatePhase
from app.schemas.debate import Claim
from app.schemas.navigation import PathResultAdapter, VerificationResultAdapter
from app.schemas.trace import RejectedClaimRecord
from app.tools.context import ToolExecutionContext

_METRIC_ALIASES: dict[str, str] = {
    "distance_m": "distance_m",
    "distancem": "distance_m",
    "distance": "distance_m",
    "turns": "turns",
    "travel_time_s": "travel_time_s",
    "traveltimes": "travel_time_s",
    "energy": "energy",
    "min_clearance_m": "min_clearance_m",
    "minclearancem": "min_clearance_m",
    "objective_cost": "objective_cost",
    "objectivecost": "objective_cost",
    "nodes_expanded": "nodes_expanded",
    "nodesexpanded": "nodes_expanded",
    "nodes_generated": "nodes_generated",
    "nodesgenerated": "nodes_generated",
    "compute_ms": "compute_ms",
    "computems": "compute_ms",
    "mean_risk": "mean_risk",
    "meanrisk": "mean_risk",
    "max_cell_risk_observed": "max_cell_risk_observed",
    "maxcellriskobserved": "max_cell_risk_observed",
}

_CANONICAL_UNIT: dict[str, str] = {
    "distance_m": "m",
    "turns": "turns",
    "travel_time_s": "s",
    "energy": "units",
    "min_clearance_m": "m",
    "objective_cost": "cost",
    "nodes_expanded": "nodes",
    "nodes_generated": "nodes",
    "compute_ms": "ms",
    "mean_risk": "risk",
    "max_cell_risk_observed": "risk",
}

_ACCEPTED_UNITS: dict[str, frozenset[str]] = {
    "distance_m": frozenset({"m", "meter", "meters"}),
    "turns": frozenset({"turns", "turn", "count"}),
    "travel_time_s": frozenset({"s", "sec", "second", "seconds"}),
    "energy": frozenset({"units", "unit", "energy", "eu", "j"}),
    "min_clearance_m": frozenset({"m", "meter", "meters"}),
    "objective_cost": frozenset({"cost", "units", "unit", "score"}),
    "nodes_expanded": frozenset({"nodes", "node", "count"}),
    "nodes_generated": frozenset({"nodes", "node", "count"}),
    "compute_ms": frozenset({"ms", "millisecond", "milliseconds"}),
    "mean_risk": frozenset({"risk", "score", "units", "unit"}),
    "max_cell_risk_observed": frozenset({"risk", "score", "units", "unit"}),
}


@dataclass(frozen=True, slots=True)
class ClaimValidationResult:
    """Validated claims, filtered evidence IDs, and rejected claim audit records."""

    claims: list[Claim] = field(default_factory=list)
    valid_evidence_ids: list[str] = field(default_factory=list)
    rejected_claims: list[RejectedClaimRecord] = field(default_factory=list)


class EvidenceValidator:
    """Deterministic validator ensuring LLM claims strictly match verified metrics."""

    def __init__(self, *, abs_tol: float = 1e-3, rel_tol: float = 1e-3) -> None:
        self._abs_tol = abs_tol
        self._rel_tol = rel_tol

    @staticmethod
    def normalize_metric_name(name: str) -> str | None:
        """Map supported camelCase/snake_case metric names to canonical VerifiedMetrics keys."""
        key = name.strip().replace("-", "_").lower()
        return _METRIC_ALIASES.get(key)

    def _reject(
        self,
        claim: Claim,
        *,
        code: str,
        reason: str,
    ) -> tuple[Claim, RejectedClaimRecord]:
        flagged = claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": f"{code}: {reason}"[:256],
            }
        )
        record = RejectedClaimRecord(
            claim_id=claim.claim_id,
            reason_code=code,
            message=reason[:512],
        )
        return flagged, record

    def validate_claim(
        self,
        claim: Claim,
        *,
        ctx: ToolExecutionContext,
    ) -> tuple[Claim, RejectedClaimRecord | None]:
        """Validate one Claim against context scope, candidate ownership, units, and values."""
        if claim.environment_revision != ctx.environment_revision:
            return self._reject(
                claim,
                code="STALE_REVISION",
                reason=(
                    f"Claim references revision {claim.environment_revision}, "
                    f"expected {ctx.environment_revision}."
                ),
            )

        ev: VerificationResultAdapter | None = ctx.evidence_store.get(claim.evidence_id)
        if ev is None:
            return self._reject(
                claim,
                code="UNKNOWN_EVIDENCE",
                reason=f"Evidence '{claim.evidence_id}' is not present in session evidence.",
            )

        if ev.environment_revision != ctx.environment_revision:
            return self._reject(
                claim,
                code="STALE_EVIDENCE",
                reason=(
                    f"Evidence '{claim.evidence_id}' has stale revision "
                    f"{ev.environment_revision}."
                ),
            )

        cand: PathResultAdapter | None = ctx.get_visible_candidate(claim.target_candidate_id)
        if cand is None:
            return self._reject(
                claim,
                code="INVALID_CANDIDATE_SCOPE",
                reason=(
                    f"Target candidate '{claim.target_candidate_id}' is unknown or inaccessible "
                    f"in phase '{ctx.phase.value}'."
                ),
            )

        if ctx.phase == DebatePhase.PROPOSAL and cand.agent_id != ctx.agent_id:
            return self._reject(
                claim,
                code="OWNERSHIP_VIOLATION",
                reason="Proposal phase claims may only reference own agent candidates.",
            )

        if cand.verification is not None and cand.verification.evidence_id != claim.evidence_id:
            return self._reject(
                claim,
                code="EVIDENCE_CANDIDATE_MISMATCH",
                reason=(
                    f"Evidence '{claim.evidence_id}' does not belong to candidate "
                    f"'{claim.target_candidate_id}'."
                ),
            )

        canonical_metric = self.normalize_metric_name(claim.metric_name)
        if canonical_metric is None:
            return self._reject(
                claim,
                code="UNKNOWN_METRIC",
                reason=f"Metric '{claim.metric_name}' is not an authoritative verified metric.",
            )

        if claim.unit is not None and claim.unit.strip():
            norm_unit = claim.unit.strip().lower()
            if norm_unit not in _ACCEPTED_UNITS[canonical_metric]:
                return self._reject(
                    claim,
                    code="UNIT_MISMATCH",
                    reason=(
                        f"Unit '{claim.unit}' is invalid for metric '{canonical_metric}' "
                        f"(expected '{_CANONICAL_UNIT[canonical_metric]}')."
                    ),
                )

        if ev.metrics is None:
            return self._reject(
                claim,
                code="MISSING_VERIFIED_METRICS",
                reason=f"Evidence '{claim.evidence_id}' carries no verified metrics.",
            )

        observed = getattr(ev.metrics, canonical_metric, None)
        if observed is None or not math.isfinite(float(observed)):
            return self._reject(
                claim,
                code="NON_FINITE_OBSERVED_METRIC",
                reason=f"Observed metric '{canonical_metric}' is missing or non-finite.",
            )

        observed_val = float(observed)
        if claim.claimed_value is not None:
            if not math.isfinite(claim.claimed_value):
                return self._reject(
                    claim,
                    code="NON_FINITE_CLAIM",
                    reason="Claimed metric value must be finite.",
                )
            tol = max(self._abs_tol, self._rel_tol * abs(observed_val))
            if abs(claim.claimed_value - observed_val) > tol:
                return self._reject(
                    claim,
                    code="NUMERICAL_MISMATCH",
                    reason=(
                        f"Claimed {canonical_metric}={claim.claimed_value} differs from "
                        f"verified value {observed_val}."
                    ),
                )

        verified_claim = claim.model_copy(
            update={
                "metric_name": canonical_metric,
                "unit": _CANONICAL_UNIT[canonical_metric],
                "verified": True,
                "rejection_reason": None,
            }
        )
        return verified_claim, None

    def validate_claims_and_evidence(
        self,
        *,
        claims: list[Claim],
        evidence_ids: list[str],
        ctx: ToolExecutionContext,
    ) -> ClaimValidationResult:
        """Validate all claims and filter evidence_ids to verified, current-revision IDs."""
        validated_claims: list[Claim] = []
        rejected: list[RejectedClaimRecord] = []

        for claim in claims:
            checked, rejection = self.validate_claim(claim, ctx=ctx)
            validated_claims.append(checked)
            if rejection is not None:
                rejected.append(rejection)

        valid_ev_ids: list[str] = []
        for idx, ev_id in enumerate(dict.fromkeys(evidence_ids)):
            ev = ctx.evidence_store.get(ev_id)
            if ev is None:
                rejected.append(
                    RejectedClaimRecord(
                        claim_id=f"ev_ref_{idx}_{ev_id[:24]}",
                        reason_code="UNKNOWN_EVIDENCE_REF",
                        message=f"Evidence reference '{ev_id}' not found in verified store.",
                    )
                )
                continue
            if ev.environment_revision != ctx.environment_revision:
                rejected.append(
                    RejectedClaimRecord(
                        claim_id=f"ev_ref_{idx}_{ev_id[:24]}",
                        reason_code="STALE_EVIDENCE_REF",
                        message=(
                            f"Evidence reference '{ev_id}' has stale revision "
                            f"{ev.environment_revision}."
                        ),
                    )
                )
                continue
            valid_ev_ids.append(ev_id)

        return ClaimValidationResult(
            claims=validated_claims,
            valid_evidence_ids=valid_ev_ids,
            rejected_claims=rejected,
        )
