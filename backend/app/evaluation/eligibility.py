"""Pure deterministic candidate eligibility filtering using Member 3 verification adapters."""

from __future__ import annotations

import math

from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import ExcludedCandidate, ExclusionReason, JudgeDecisionOutcome
from app.schemas.navigation import (
    EnvironmentSummary,
    PathResultAdapter,
    PathSearchStatus,
    VerifiedMetrics,
)
from app.schemas.orchestration import AgentFailureRecord


def all_scoring_metrics_finite(metrics: VerifiedMetrics) -> bool:
    """Return True iff every metric required for scoring is finite and non-negative."""
    values = (
        metrics.distance_m,
        float(metrics.turns),
        metrics.travel_time_s,
        metrics.energy,
        metrics.min_clearance_m,
        metrics.compute_ms,
    )
    return all(math.isfinite(v) and v >= 0.0 for v in values)


def evaluate_candidate_eligibility(
    candidate: PathResultAdapter,
    evidence_store: dict[str, EvidenceRecord],
    *,
    expected_revision: int,
    environment_summary: EnvironmentSummary | None = None,
) -> tuple[bool, list[ExclusionReason]]:
    """
    Validate whether a PathResultAdapter satisfies all hard eligibility invariants.

    Never implements geometry or collision detection; enforces Member 3's verification
    results, endpoint consistency, finite metrics, and store provenance.
    """
    reasons: list[ExclusionReason] = []

    if candidate.environment_revision != expected_revision:
        reasons.append(
            ExclusionReason(
                code="STALE_ENVIRONMENT_REVISION",
                message=(
                    f"Candidate revision {candidate.environment_revision} does not match "
                    f"frozen environment revision {expected_revision}."
                ),
                details={
                    "candidateRevision": candidate.environment_revision,
                    "expectedRevision": expected_revision,
                },
            )
        )

    verification = candidate.verification
    if verification is None:
        reasons.append(
            ExclusionReason(
                code="MISSING_VERIFICATION",
                message="Candidate carries no VerificationResultAdapter.",
            )
        )
        return False, reasons

    ev_record = evidence_store.get(verification.evidence_id)
    if ev_record is None:
        reasons.append(
            ExclusionReason(
                code="MISSING_EVIDENCE",
                message=(
                    f"Authoritative evidence '{verification.evidence_id}' "
                    "is missing from canonical store."
                ),
                details={"evidenceId": verification.evidence_id},
            )
        )
    else:
        if (
            ev_record.candidate_id != candidate.candidate_id
            or ev_record.agent_id != candidate.agent_id
        ):
            reasons.append(
                ExclusionReason(
                    code="INCONSISTENT_EVIDENCE_PROVENANCE",
                    message=(
                        f"Evidence '{verification.evidence_id}' provenance "
                        f"({ev_record.agent_id}/{ev_record.candidate_id}) mismatches candidate "
                        f"({candidate.agent_id}/{candidate.candidate_id})."
                    ),
                )
            )
        if ev_record.environment_revision != expected_revision:
            reasons.append(
                ExclusionReason(
                    code="STALE_EVIDENCE_REVISION",
                    message=(
                        f"Evidence '{verification.evidence_id}' belongs to revision "
                        f"{ev_record.environment_revision}, expected {expected_revision}."
                    ),
                )
            )
        verification = ev_record.verification

    if verification.environment_revision != expected_revision:
        reasons.append(
            ExclusionReason(
                code="STALE_VERIFICATION_REVISION",
                message=(
                    f"Verification revision {verification.environment_revision} "
                    f"does not match {expected_revision}."
                ),
            )
        )

    if candidate.status != PathSearchStatus.FOUND:
        reasons.append(
            ExclusionReason(
                code=f"OUTCOME_{candidate.status.value.upper()}",
                message=f"Planner status is '{candidate.status.value}', not 'found'.",
                details={"status": candidate.status.value},
            )
        )

    if not candidate.path:
        reasons.append(
            ExclusionReason(
                code="EMPTY_PATH",
                message="Candidate path has no coordinates.",
            )
        )
    elif environment_summary is not None:
        if candidate.path[0].as_tuple() != environment_summary.start.as_tuple():
            reasons.append(
                ExclusionReason(
                    code="START_MISMATCH",
                    message="Path does not start at mission start coordinate.",
                )
            )
        if candidate.path[-1].as_tuple() != environment_summary.goal.as_tuple():
            reasons.append(
                ExclusionReason(
                    code="GOAL_MISMATCH",
                    message="Path does not reach mission goal coordinate.",
                )
            )

    if not verification.valid:
        reasons.append(
            ExclusionReason(
                code="INVALID_VERIFICATION",
                message="Authoritative verifier marked this path invalid.",
            )
        )

    for violation in verification.violations:
        if violation.severity == "error":
            reasons.append(
                ExclusionReason(
                    code=violation.code,
                    message=violation.message,
                    details={
                        "cell": [violation.cell.row, violation.cell.col] if violation.cell else None
                    },
                )
            )

    if verification.metrics is None:
        reasons.append(
            ExclusionReason(
                code="MISSING_METRICS",
                message="Verified navigation metrics are missing.",
            )
        )
    elif not all_scoring_metrics_finite(verification.metrics):
        reasons.append(
            ExclusionReason(
                code="MALFORMED_METRICS",
                message="One or more required scoring metrics are non-finite or negative.",
            )
        )

    return (len(reasons) == 0), reasons


def filter_eligible_candidates(
    candidates: dict[str, PathResultAdapter],
    evidence_store: dict[str, EvidenceRecord],
    *,
    expected_revision: int,
    environment_summary: EnvironmentSummary | None = None,
) -> tuple[list[PathResultAdapter], list[ExcludedCandidate]]:
    """Partition candidates into deterministic eligible list and structured exclusions."""
    eligible: list[PathResultAdapter] = []
    excluded: list[ExcludedCandidate] = []

    for candidate_id in sorted(candidates):
        candidate = candidates[candidate_id]
        is_ok, reasons = evaluate_candidate_eligibility(
            candidate,
            evidence_store,
            expected_revision=expected_revision,
            environment_summary=environment_summary,
        )
        if is_ok:
            eligible.append(candidate)
        else:
            excluded.append(
                ExcludedCandidate(
                    candidate_id=candidate.candidate_id,
                    agent_id=candidate.agent_id,
                    revision=candidate.revision,
                    reasons=reasons,
                )
            )

    return eligible, excluded


def classify_no_eligible_outcome(
    candidates: dict[str, PathResultAdapter],
    failures: list[AgentFailureRecord] | None = None,
) -> tuple[JudgeDecisionOutcome, str]:
    """Distinguish proven infeasibility, search limits, invalid candidates, and no-route cases."""
    values = list(candidates.values())
    if not values:
        if failures:
            return (
                JudgeDecisionOutcome.EXECUTION_FAILURE,
                "No candidate routes were produced due to agent or runtime execution failures.",
            )
        return (
            JudgeDecisionOutcome.NO_FEASIBLE_CANDIDATE,
            "No feasible navigation candidate was observed.",
        )

    statuses = {c.status for c in values}
    if PathSearchStatus.FOUND in statuses:
        return (
            JudgeDecisionOutcome.INVALID_CANDIDATES,
            "All generated route candidates failed mandatory verification or hard constraints.",
        )

    if PathSearchStatus.SEARCH_LIMIT in statuses:
        return (
            JudgeDecisionOutcome.SEARCH_LIMIT,
            "Search expansion or time limits prevented finding a verified feasible candidate.",
        )

    all_infeasible = all(c.status == PathSearchStatus.INFEASIBLE for c in values) and not failures
    if all_infeasible:
        return (
            JudgeDecisionOutcome.PROVEN_INFEASIBLE,
            (
                "Authoritative planners proved that no valid route exists "
                "under current mission constraints."
            ),
        )

    return (
        JudgeDecisionOutcome.NO_FEASIBLE_CANDIDATE,
        "No acceptable feasible candidate route was found.",
    )
