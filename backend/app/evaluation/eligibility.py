"""Pure deterministic candidate eligibility filtering using Member 3 verification evidence."""

from __future__ import annotations

from app.schemas.debate import AgentFailureRecord
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import ExcludedCandidate, ExclusionReason, JudgeDecisionOutcome
from app.schemas.navigation import PathOutcome, PathResult


def evaluate_candidate_eligibility(
    candidate: PathResult,
    evidence_store: dict[str, EvidenceRecord],
    *,
    expected_revision: int,
) -> tuple[bool, list[ExclusionReason]]:
    """
    Validate whether a PathResult satisfies all hard eligibility invariants.

    Never performs path geometry or collision math independently; relies exclusively on
    Member 3's authoritative VerificationResult and canonical store provenance.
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

    if verification.path_hash != candidate.path_hash:
        reasons.append(
            ExclusionReason(
                code="PATH_HASH_MISMATCH",
                message="Candidate path hash does not match verified path hash.",
                details={
                    "candidatePathHash": candidate.path_hash,
                    "verifiedPathHash": verification.path_hash,
                },
            )
        )

    if candidate.outcome != PathOutcome.FOUND:
        reasons.append(
            ExclusionReason(
                code=f"OUTCOME_{candidate.outcome.value.upper()}",
                message=f"Planner outcome is '{candidate.outcome.value}', not 'found'.",
                details={"outcome": candidate.outcome.value},
            )
        )

    if not verification.valid:
        reasons.append(
            ExclusionReason(
                code="INVALID_VERIFICATION",
                message="Authoritative verifier marked this path invalid.",
            )
        )

    if not verification.reaches_goal:
        reasons.append(
            ExclusionReason(
                code="GOAL_NOT_REACHED",
                message="Path does not reach the mission goal cell.",
            )
        )

    if not verification.checkpoints_satisfied:
        reasons.append(
            ExclusionReason(
                code="CHECKPOINTS_UNMET",
                message="Path fails to satisfy ordered mission checkpoints.",
            )
        )

    if not verification.hard_constraints_satisfied:
        reasons.append(
            ExclusionReason(
                code="HARD_CONSTRAINT_VIOLATION",
                message="Path violates one or more mandatory hard constraints.",
            )
        )

    for violation in verification.violations:
        if violation.severity == "hard":
            reasons.append(
                ExclusionReason(
                    code=violation.code,
                    message=violation.message,
                    details={
                        "cell": list(violation.cell) if violation.cell else None,
                        "segmentIndex": violation.segment_index,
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
    elif not verification.metrics.all_scoring_metrics_finite():
        reasons.append(
            ExclusionReason(
                code="MALFORMED_METRICS",
                message="One or more required scoring metrics are non-finite or negative.",
            )
        )

    return (len(reasons) == 0), reasons


def filter_eligible_candidates(
    candidates: dict[str, PathResult],
    evidence_store: dict[str, EvidenceRecord],
    *,
    expected_revision: int,
) -> tuple[list[PathResult], list[ExcludedCandidate]]:
    """Partition candidates into deterministic eligible list and structured exclusions."""
    eligible: list[PathResult] = []
    excluded: list[ExcludedCandidate] = []

    for candidate_id in sorted(candidates):
        candidate = candidates[candidate_id]
        is_ok, reasons = evaluate_candidate_eligibility(
            candidate,
            evidence_store,
            expected_revision=expected_revision,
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
    candidates: dict[str, PathResult],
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

    outcomes = {c.outcome for c in values}
    if PathOutcome.FOUND in outcomes:
        return (
            JudgeDecisionOutcome.INVALID_CANDIDATES,
            "All generated route candidates failed mandatory verification or hard constraints.",
        )

    if PathOutcome.SEARCH_LIMIT in outcomes:
        return (
            JudgeDecisionOutcome.SEARCH_LIMIT,
            "Search expansion or time limits prevented finding a verified feasible candidate.",
        )

    all_proved_infeasible = (
        all(c.outcome == PathOutcome.INFEASIBLE and c.planner_proof_infeasible for c in values)
        and not failures
    )
    if all_proved_infeasible:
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
