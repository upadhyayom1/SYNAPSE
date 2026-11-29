"""Shared deterministic validation of M1/M2 structured claims against canonical evidence."""

from __future__ import annotations

import math

from app.schemas.debate import Claim
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResultAdapter, VerifiedMetrics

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

_ACCEPTED_UNITS: dict[str, frozenset[str]] = {
    "distance_m": frozenset({"m", "meter", "meters", ""}),
    "turns": frozenset({"turns", "turn", "count", ""}),
    "travel_time_s": frozenset({"s", "sec", "second", "seconds", ""}),
    "energy": frozenset({"units", "unit", "energy", "eu", "j", "modeled_units", ""}),
    "min_clearance_m": frozenset({"m", "meter", "meters", ""}),
    "objective_cost": frozenset({"cost", "units", "unit", "score", "objective_units", ""}),
    "nodes_expanded": frozenset({"nodes", "node", "count", ""}),
    "nodes_generated": frozenset({"nodes", "node", "count", ""}),
    "compute_ms": frozenset({"ms", "millisecond", "milliseconds", ""}),
    "mean_risk": frozenset({"risk", "score", "units", "unit", ""}),
    "max_cell_risk_observed": frozenset({"risk", "score", "units", "unit", ""}),
}

_BOOL_VERIFICATION_FIELDS = frozenset({"valid"})


def _approx_equal(claimed: float, actual: float) -> bool:
    if not (math.isfinite(claimed) and math.isfinite(actual)):
        return False
    tol = max(1e-3, 1e-3 * abs(actual))
    return abs(claimed - actual) <= tol


def validate_claim_against_evidence(
    claim: Claim,
    candidates: dict[str, PathResultAdapter],
    evidence_store: dict[str, EvidenceRecord],
    *,
    expected_revision: int,
) -> Claim:
    """
    Validate a Member 1 Claim against canonical candidate and verification evidence stores.

    Returns a copy of `claim` with `verified=True/False` and `rejection_reason`.
    """
    if claim.environment_revision != expected_revision:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": (
                    f"STALE_REVISION: Claim revision {claim.environment_revision} "
                    f"!= expected {expected_revision}."
                )[:256],
            }
        )

    candidate = candidates.get(claim.target_candidate_id)
    if candidate is None:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": f"UNKNOWN_CANDIDATE: '{claim.target_candidate_id}'."[:256],
            }
        )
    if candidate.environment_revision != expected_revision:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": (
                    f"STALE_CANDIDATE: Candidate '{claim.target_candidate_id}' revision "
                    f"{candidate.environment_revision} != {expected_revision}."
                )[:256],
            }
        )

    ev_record = evidence_store.get(claim.evidence_id)
    if ev_record is None:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": f"UNKNOWN_EVIDENCE: '{claim.evidence_id}'."[:256],
            }
        )
    if ev_record.candidate_id != claim.target_candidate_id:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": (
                    f"EVIDENCE_CANDIDATE_MISMATCH: Evidence '{claim.evidence_id}' belongs to "
                    f"'{ev_record.candidate_id}', not '{claim.target_candidate_id}'."
                )[:256],
            }
        )
    if ev_record.environment_revision != expected_revision:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": (
                    f"STALE_EVIDENCE: Evidence '{claim.evidence_id}' revision "
                    f"{ev_record.environment_revision} != {expected_revision}."
                )[:256],
            }
        )

    verification = ev_record.verification
    raw_key = claim.metric_name.strip().replace("-", "_").lower()

    if raw_key in _BOOL_VERIFICATION_FIELDS:
        return claim.model_copy(
            update={
                "verified": bool(verification.valid),
                "rejection_reason": None if verification.valid else "Verification valid=False.",
            }
        )

    canonical_metric = _METRIC_ALIASES.get(raw_key)
    if canonical_metric is None:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": (
                    f"UNKNOWN_METRIC: Unsupported metric '{claim.metric_name}'."
                )[:256],
            }
        )

    if verification.metrics is None:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": (
                    f"MISSING_METRICS: Evidence '{claim.evidence_id}' lacks verified metrics."
                )[:256],
            }
        )

    norm_unit = (claim.unit or "").strip().lower()
    if norm_unit not in _ACCEPTED_UNITS[canonical_metric]:
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": (
                    f"UNIT_MISMATCH: Unit '{claim.unit}' incompatible with '{canonical_metric}'."
                )[:256],
            }
        )

    metrics: VerifiedMetrics = verification.metrics
    actual_val = float(getattr(metrics, canonical_metric))
    if claim.claimed_value is not None and not _approx_equal(
        float(claim.claimed_value), actual_val
    ):
        return claim.model_copy(
            update={
                "verified": False,
                "rejection_reason": (
                    f"NUMERICAL_MISMATCH: Claimed {canonical_metric}={claim.claimed_value} "
                    f"mismatches verified {actual_val}."
                )[:256],
            }
        )

    return claim.model_copy(
        update={
            "metric_name": canonical_metric,
            "verified": True,
            "rejection_reason": None,
        }
    )
