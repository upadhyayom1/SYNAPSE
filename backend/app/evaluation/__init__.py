"""Deterministic candidate eligibility, normalization, scoring, and ranking."""

from app.evaluation.claims import validate_claim_against_evidence
from app.evaluation.eligibility import (
    all_scoring_metrics_finite,
    classify_no_eligible_outcome,
    evaluate_candidate_eligibility,
    filter_eligible_candidates,
)
from app.evaluation.normalization import clamp, normalize_metric
from app.evaluation.ranking import EvaluationSummary, evaluate_candidates, rank_candidates
from app.evaluation.scoring import score_candidate

__all__ = [
    "EvaluationSummary",
    "all_scoring_metrics_finite",
    "clamp",
    "classify_no_eligible_outcome",
    "evaluate_candidate_eligibility",
    "evaluate_candidates",
    "filter_eligible_candidates",
    "normalize_metric",
    "rank_candidates",
    "score_candidate",
    "validate_claim_against_evidence",
]
