"""Deterministic candidate ranking and full evaluation pipeline."""

from __future__ import annotations

from dataclasses import dataclass

from app.evaluation.eligibility import classify_no_eligible_outcome, filter_eligible_candidates
from app.evaluation.scoring import score_candidate
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import (
    CandidateScoreBreakdown,
    ExcludedCandidate,
    JudgeConfig,
    JudgeDecisionOutcome,
    TieBreakPolicy,
)
from app.schemas.navigation import EnvironmentSummary, PathResultAdapter
from app.schemas.orchestration import AgentFailureRecord


@dataclass(slots=True)
class EvaluationSummary:
    """Complete deterministic output of candidate eligibility, scoring, and ranking."""

    eligible_candidates: list[PathResultAdapter]
    excluded_candidates: list[ExcludedCandidate]
    ranked_candidates: list[CandidateScoreBreakdown]
    no_eligible_outcome: JudgeDecisionOutcome | None
    no_eligible_reason: str | None


def _rank_sort_key(
    item: CandidateScoreBreakdown,
    policy: TieBreakPolicy,
) -> tuple[float, float, float, str]:
    rounded_score = round(item.total_score, 9)
    if policy == TieBreakPolicy.DISTANCE_THEN_CLEARANCE_THEN_ID:
        return (
            -rounded_score,
            item.verified_distance_m,
            -item.verified_clearance_m,
            item.candidate_id,
        )
    return (
        -rounded_score,
        -item.verified_clearance_m,
        item.verified_distance_m,
        item.candidate_id,
    )


def rank_candidates(
    eligible_candidates: list[PathResultAdapter],
    judge_config: JudgeConfig,
) -> list[CandidateScoreBreakdown]:
    """Score and sort eligible candidates independently of agent completion order."""
    breakdowns = [score_candidate(candidate, judge_config) for candidate in eligible_candidates]
    breakdowns.sort(key=lambda b: _rank_sort_key(b, judge_config.tie_break_policy))
    return [
        breakdown.model_copy(update={"rank": idx + 1})
        for idx, breakdown in enumerate(breakdowns)
    ]


def evaluate_candidates(
    candidates: dict[str, PathResultAdapter],
    evidence_store: dict[str, EvidenceRecord],
    judge_config: JudgeConfig,
    *,
    expected_revision: int,
    environment_summary: EnvironmentSummary | None = None,
    failures: list[AgentFailureRecord] | None = None,
) -> EvaluationSummary:
    """Run eligibility filtering, normalization, weighted scoring, and ranking."""
    eligible, excluded = filter_eligible_candidates(
        candidates,
        evidence_store,
        expected_revision=expected_revision,
        environment_summary=environment_summary,
    )
    if not eligible:
        outcome, reason = classify_no_eligible_outcome(candidates, failures)
        return EvaluationSummary(
            eligible_candidates=[],
            excluded_candidates=excluded,
            ranked_candidates=[],
            no_eligible_outcome=outcome,
            no_eligible_reason=reason,
        )

    ranked = rank_candidates(eligible, judge_config)
    return EvaluationSummary(
        eligible_candidates=eligible,
        excluded_candidates=excluded,
        ranked_candidates=ranked,
        no_eligible_outcome=None,
        no_eligible_reason=None,
    )
