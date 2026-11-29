"""Shared deterministic validation of structured claims against canonical evidence."""

from __future__ import annotations

import math

from app.schemas.evidence import Claim, ClaimRelation, ClaimStatus, EvidenceRecord
from app.schemas.navigation import NavigationMetrics, PathResult

_NUMERIC_METRICS: dict[str, set[str]] = {
    "distance_m": {"m", "meter", "meters", ""},
    "travel_time_s": {"s", "sec", "seconds", ""},
    "turns": {"count", "turns", "turn", ""},
    "min_clearance_m": {"m", "meter", "meters", ""},
    "energy": {"modeled_units", "units", "energy", ""},
    "compute_ms": {"ms", "millisecond", "milliseconds", ""},
    "nodes_expanded": {"count", "nodes", ""},
    "nodes_generated": {"count", "nodes", ""},
    "objective_cost": {"objective_units", "units", ""},
}

_BOOL_VERIFICATION_FIELDS = {
    "valid",
    "reaches_goal",
    "checkpoints_satisfied",
    "hard_constraints_satisfied",
}


def _approx_equal(claimed: float, actual: float) -> bool:
    if not (math.isfinite(claimed) and math.isfinite(actual)):
        return False
    tol = max(1e-4, 1e-3 * abs(actual))
    return abs(claimed - actual) <= tol


def _check_relation(
    left: float,
    right: float,
    relation: ClaimRelation,
) -> bool:
    tol = max(1e-6, 1e-6 * max(abs(left), abs(right)))
    if relation == ClaimRelation.EQUALS:
        return abs(left - right) <= max(1e-4, 1e-3 * abs(right))
    if relation == ClaimRelation.LESS_THAN:
        return left < right - tol
    if relation == ClaimRelation.GREATER_THAN:
        return left > right + tol
    if relation == ClaimRelation.LESS_OR_EQUAL:
        return left <= right + tol
    if relation == ClaimRelation.GREATER_OR_EQUAL:
        return left >= right - tol
    return True


def validate_claim_against_evidence(
    claim: Claim,
    candidates: dict[str, PathResult],
    evidence_store: dict[str, EvidenceRecord],
    *,
    expected_revision: int,
) -> Claim:
    """
    Validate a Claim against canonical candidate and verification evidence stores.

    Returns a copy of `claim` marked VALIDATED or REJECTED with `validation_note`.
    """
    candidate = candidates.get(claim.candidate_id)
    if candidate is None:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": f"Unknown candidate_id '{claim.candidate_id}'.",
            }
        )
    if candidate.environment_revision != expected_revision:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": (
                    f"Candidate '{claim.candidate_id}' revision {candidate.environment_revision} "
                    f"!= expected {expected_revision}."
                ),
            }
        )

    ev_record = evidence_store.get(claim.evidence_id)
    if ev_record is None:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": f"Unknown evidence_id '{claim.evidence_id}'.",
            }
        )
    if ev_record.candidate_id != claim.candidate_id:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": (
                    f"Evidence '{claim.evidence_id}' belongs to candidate "
                    f"'{ev_record.candidate_id}', not '{claim.candidate_id}'."
                ),
            }
        )
    if ev_record.environment_revision != expected_revision:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": (
                    f"Evidence '{claim.evidence_id}' revision {ev_record.environment_revision} "
                    f"!= expected {expected_revision}."
                ),
            }
        )

    verification = ev_record.verification
    key = claim.metric_key

    if key in _BOOL_VERIFICATION_FIELDS:
        actual_bool = bool(getattr(verification, key))
        if not isinstance(claim.value, bool) or claim.value != actual_bool:
            return claim.model_copy(
                update={
                    "status": ClaimStatus.REJECTED,
                    "validation_note": (
                        f"Claimed {key}={claim.value!r} contradicts verified value {actual_bool!r}."
                    ),
                }
            )
        return claim.model_copy(
            update={"status": ClaimStatus.VALIDATED, "validation_note": "Verified boolean check."}
        )

    if key == "violations" and claim.relation == ClaimRelation.VIOLATION_REPORT:
        has_violations = len(verification.violations) > 0
        if isinstance(claim.value, bool) and claim.value != has_violations:
            return claim.model_copy(
                update={
                    "status": ClaimStatus.REJECTED,
                    "validation_note": "Claimed violation presence contradicts verification.",
                }
            )
        return claim.model_copy(
            update={
                "status": ClaimStatus.VALIDATED,
                "validation_note": "Verified violation report.",
            }
        )

    if key not in _NUMERIC_METRICS:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": f"Unsupported metric_key '{key}'.",
            }
        )

    if verification.metrics is None:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": f"Evidence '{claim.evidence_id}' has no verified metrics.",
            }
        )

    allowed_units = _NUMERIC_METRICS[key]
    if claim.unit.strip().lower() not in allowed_units:
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": f"Unit '{claim.unit}' is incompatible with metric '{key}'.",
            }
        )

    if not isinstance(claim.value, (int, float)) or isinstance(claim.value, bool):
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": f"Numeric value expected for metric '{key}'.",
            }
        )

    metrics: NavigationMetrics = verification.metrics
    actual_val = float(getattr(metrics, key))
    if not _approx_equal(float(claim.value), actual_val):
        return claim.model_copy(
            update={
                "status": ClaimStatus.REJECTED,
                "validation_note": (
                    f"Claimed {key}={claim.value} mismatches verified value {actual_val}."
                ),
            }
        )

    if claim.compared_candidate_id is not None:
        comp_cand = candidates.get(claim.compared_candidate_id)
        if comp_cand is None or comp_cand.environment_revision != expected_revision:
            return claim.model_copy(
                update={
                    "status": ClaimStatus.REJECTED,
                    "validation_note": (
                        f"Compared candidate '{claim.compared_candidate_id}' is missing or stale."
                    ),
                }
            )
        if key == "objective_cost" and comp_cand.objective != candidate.objective:
            return claim.model_copy(
                update={
                    "status": ClaimStatus.REJECTED,
                    "validation_note": (
                        "Cannot compare heterogeneous objective_cost across different objectives "
                        f"('{candidate.objective.value}' vs '{comp_cand.objective.value}')."
                    ),
                }
            )

        comp_ev_id = claim.compared_evidence_id or comp_cand.verification.evidence_id
        comp_ev = evidence_store.get(comp_ev_id)
        if (
            comp_ev is None
            or comp_ev.candidate_id != comp_cand.candidate_id
            or comp_ev.environment_revision != expected_revision
            or comp_ev.verification.metrics is None
        ):
            return claim.model_copy(
                update={
                    "status": ClaimStatus.REJECTED,
                    "validation_note": (
                        f"Compared evidence '{comp_ev_id}' is missing, stale, or lacks metrics."
                    ),
                }
            )
        comp_actual = float(getattr(comp_ev.verification.metrics, key))
        if claim.compared_value is not None:
            if not isinstance(claim.compared_value, (int, float)) or isinstance(
                claim.compared_value, bool
            ):
                return claim.model_copy(
                    update={
                        "status": ClaimStatus.REJECTED,
                        "validation_note": "Compared value must be numeric.",
                    }
                )
            if not _approx_equal(float(claim.compared_value), comp_actual):
                return claim.model_copy(
                    update={
                        "status": ClaimStatus.REJECTED,
                        "validation_note": (
                            f"Claimed compared_value={claim.compared_value} mismatches "
                            f"verified value {comp_actual}."
                        ),
                    }
                )
        if not _check_relation(actual_val, comp_actual, claim.relation):
            return claim.model_copy(
                update={
                    "status": ClaimStatus.REJECTED,
                    "validation_note": (
                        f"Comparison relation '{claim.relation.value}' does not hold for "
                        f"{actual_val} vs {comp_actual}."
                    ),
                }
            )

    return claim.model_copy(
        update={
            "status": ClaimStatus.VALIDATED,
            "validation_note": "Verified against canonical navigation evidence.",
        }
    )
