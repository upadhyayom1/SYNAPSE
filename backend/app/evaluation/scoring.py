"""Deterministic weighted scoring from verified navigation metrics."""

from __future__ import annotations

import math

from app.evaluation.normalization import normalize_metric
from app.schemas.judge import (
    SCORING_METRIC_KEYS,
    CandidateScoreBreakdown,
    JudgeConfig,
    MetricScoreDetail,
)
from app.schemas.navigation import PathResultAdapter, VerifiedMetrics


def _extract_metric_value(metrics: VerifiedMetrics, key: str) -> float:
    raw = getattr(metrics, key, None)
    if raw is None:
        raise ValueError(f"Required scoring metric '{key}' is missing.")
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(f"Required scoring metric '{key}' is non-finite ({raw!r}).")
    return value


def score_candidate(
    candidate: PathResultAdapter,
    judge_config: JudgeConfig,
    *,
    rank: int = 1,
) -> CandidateScoreBreakdown:
    """Compute a complete transparent weighted score breakdown for one eligible candidate."""
    if candidate.verification is None or candidate.verification.metrics is None:
        raise ValueError(f"Candidate '{candidate.candidate_id}' has no verified metrics.")
    metrics = candidate.verification.metrics

    original_weights = judge_config.weights.as_dict()
    normalized_weights = judge_config.weights.normalized()

    details: dict[str, MetricScoreDetail] = {}
    total_fraction = 0.0

    for metric_key in SCORING_METRIC_KEYS:
        anchor = judge_config.anchors.get(metric_key)
        if anchor is None:
            raise ValueError(
                f"Missing required normalization anchor for metric '{metric_key}'."
            )

        raw_value = _extract_metric_value(metrics, metric_key)
        utility = normalize_metric(
            raw_value,
            anchor,
            neutral_zero_range_utility=judge_config.neutral_zero_range_utility,
        )
        orig_w = original_weights[metric_key]
        norm_w = normalized_weights[metric_key]
        contribution = 100.0 * norm_w * utility
        total_fraction += norm_w * utility

        details[metric_key] = MetricScoreDetail(
            metric_key=metric_key,
            raw_value=raw_value,
            unit=anchor.unit,
            direction=anchor.direction,
            lower_anchor=anchor.lower,
            upper_anchor=anchor.upper,
            utility=utility,
            original_weight=orig_w,
            normalized_weight=norm_w,
            weighted_contribution=contribution,
        )

    total_score = 100.0 * total_fraction
    return CandidateScoreBreakdown(
        candidate_id=candidate.candidate_id,
        agent_id=candidate.agent_id,
        revision=candidate.revision,
        rank=rank,
        total_score=total_score,
        metrics=details,
        policy_version=judge_config.criteria_version,
        tie_break_policy=judge_config.tie_break_policy,
        verified_clearance_m=float(metrics.min_clearance_m),
        verified_distance_m=float(metrics.distance_m),
    )
