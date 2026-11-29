"""Deterministic judge fallback and no-candidate verdict policies."""

from __future__ import annotations

from app.evaluation.ranking import EvaluationSummary
from app.schemas.agent import UsageMetrics
from app.schemas.judge import (
    AlternativeSummary,
    JudgeConfig,
    JudgeDecisionOutcome,
    JudgeVerdict,
)
from app.schemas.navigation import PathResultAdapter


def build_no_candidate_verdict(
    summary: EvaluationSummary,
    judge_config: JudgeConfig,
    *,
    environment_revision: int,
    usage: UsageMetrics | None = None,
) -> JudgeVerdict:
    """Build an explicit structured verdict when zero eligible candidates exist."""
    outcome = summary.no_eligible_outcome or JudgeDecisionOutcome.NO_FEASIBLE_CANDIDATE
    reason = summary.no_eligible_reason or "No eligible navigation candidate observed."

    return JudgeVerdict(
        outcome=outcome,
        selected_candidate_id=None,
        ranked_candidates=[],
        excluded_candidates=summary.excluded_candidates,
        rationale=reason,
        constraint_satisfaction_summary="No candidate satisfied all mandatory mission constraints.",
        key_trade_offs=[],
        rejected_alternatives=[
            AlternativeSummary(
                candidate_id=ex.candidate_id,
                reason="; ".join(r.message for r in ex.reasons),
            )
            for ex in summary.excluded_candidates
        ],
        evidence_ids=[],
        debate_influenced_outcome=False,
        debate_influence_summary="No eligible candidate was available for selection.",
        criteria_version=judge_config.criteria_version,
        weights=judge_config.weights.as_dict(),
        normalized_weights=judge_config.weights.normalized(),
        anchors=judge_config.anchors,
        score_tolerance=judge_config.score_tolerance,
        tie_break_policy=judge_config.tie_break_policy,
        environment_revision=environment_revision,
        fallback_used=False,
        degraded_ai_judgment=False,
        fallback_reason=None,
        selection_policy_used="no_eligible_candidate",
        validation_errors=[],
        repair_attempted=False,
        judge_usage=usage or UsageMetrics(),
    )


def build_deterministic_fallback_verdict(
    summary: EvaluationSummary,
    candidates: dict[str, PathResultAdapter],
    judge_config: JudgeConfig,
    *,
    environment_revision: int,
    fallback_reason: str,
    validation_errors: list[str] | None = None,
    repair_attempted: bool = False,
    usage: UsageMetrics | None = None,
    debate_influenced: bool = False,
) -> JudgeVerdict:
    """
    Construct an explicit degraded deterministic verdict selecting rank #1 eligible candidate.

    Never labels deterministic fallback as a successful AI judgment.
    """
    if not summary.ranked_candidates:
        return build_no_candidate_verdict(
            summary,
            judge_config,
            environment_revision=environment_revision,
            usage=usage,
        )

    top = summary.ranked_candidates[0]
    top_candidate = candidates[top.candidate_id]
    evidence_ids = [top_candidate.verification.evidence_id] if top_candidate.verification else []

    rejected_alts = [
        AlternativeSummary(
            candidate_id=item.candidate_id,
            reason=(
                f"Ranked #{item.rank} with deterministic score {item.total_score:.2f} "
                f"(below top score {top.total_score:.2f} or tie-breaker)."
            ),
        )
        for item in summary.ranked_candidates[1:]
    ]
    for ex in summary.excluded_candidates:
        rejected_alts.append(
            AlternativeSummary(
                candidate_id=ex.candidate_id,
                reason="Excluded: " + "; ".join(r.message for r in ex.reasons),
            )
        )

    is_refined = top_candidate.parent_candidate_id is not None
    return JudgeVerdict(
        outcome=JudgeDecisionOutcome.SELECTED_WITH_FALLBACK,
        selected_candidate_id=top.candidate_id,
        ranked_candidates=summary.ranked_candidates,
        excluded_candidates=summary.excluded_candidates,
        rationale=(
            f"Deterministic fallback selected top-ranked eligible candidate '{top.candidate_id}' "
            f"(agent '{top.agent_id}', score {top.total_score:.2f}/100, "
            f"distance {top.verified_distance_m:.2f}m, clearance {top.verified_clearance_m:.2f}m). "
            f"AI judge fallback reason: {fallback_reason}"
        ),
        constraint_satisfaction_summary=(
            "Verified by authoritative navigation checks: goal reached, checkpoints met, "
            "and hard constraints satisfied."
        ),
        key_trade_offs=[
            (
                f"Selected candidate scored {top.total_score:.2f} under policy "
                f"'{judge_config.preset.value}' ({judge_config.tie_break_policy.value})."
            )
        ],
        rejected_alternatives=rejected_alts,
        evidence_ids=evidence_ids,
        debate_influenced_outcome=debate_influenced or is_refined,
        debate_influence_summary=(
            "Winning candidate originated from debate-driven refinement."
            if is_refined
            else "Selected deterministically after fallback from AI judge."
        ),
        criteria_version=judge_config.criteria_version,
        weights=judge_config.weights.as_dict(),
        normalized_weights=judge_config.weights.normalized(),
        anchors=judge_config.anchors,
        score_tolerance=judge_config.score_tolerance,
        tie_break_policy=judge_config.tie_break_policy,
        environment_revision=environment_revision,
        fallback_used=True,
        degraded_ai_judgment=True,
        fallback_reason=fallback_reason,
        selection_policy_used="deterministic_fallback",
        validation_errors=validation_errors or [],
        repair_attempted=repair_attempted,
        judge_usage=usage or UsageMetrics(),
    )
