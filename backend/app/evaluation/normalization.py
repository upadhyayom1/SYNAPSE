"""Deterministic fixed-anchor metric normalization functions."""

from __future__ import annotations

import math

from app.schemas.judge import MetricAnchor, MetricDirection


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """Clamp numeric value into [low, high]."""
    return max(low, min(high, value))


def normalize_metric(
    value: float,
    anchor: MetricAnchor,
    *,
    neutral_zero_range_utility: float = 0.5,
) -> float:
    """
    Normalize a verified numeric metric against fixed scenario anchors [lower, upper].

    - LOWER_IS_BETTER: clamp((upper - value) / (upper - lower), 0, 1)
    - HIGHER_IS_BETTER: clamp((value - lower) / (upper - lower), 0, 1)
    - If upper == lower: returns documented neutral constant (default 0.5).
    """
    if not math.isfinite(value):
        raise ValueError(f"Metric '{anchor.metric_key}' value must be finite; got {value!r}.")
    if not (math.isfinite(anchor.lower) and math.isfinite(anchor.upper)):
        raise ValueError(f"Anchor bounds for '{anchor.metric_key}' must be finite.")
    if anchor.lower > anchor.upper:
        raise ValueError(
            f"Anchor bounds for '{anchor.metric_key}' are reversed: "
            f"[{anchor.lower}, {anchor.upper}]."
        )

    span = anchor.upper - anchor.lower
    if span == 0.0:
        return neutral_zero_range_utility

    if anchor.direction == MetricDirection.LOWER_IS_BETTER:
        raw_utility = (anchor.upper - value) / span
    else:
        raw_utility = (value - anchor.lower) / span
    return clamp(raw_utility, 0.0, 1.0)
