"""Controlled three-arm RoboDebate benchmarking suite."""

from app.benchmarks.metrics import (
    aggregate_mode_stats,
    compute_paired_comparisons,
    extract_run_record,
    summarize_numeric,
)
from app.benchmarks.modes import (
    FrozenProposalReplayRuntime,
    build_mode_debate_config,
    extract_frozen_proposal_results,
)
from app.benchmarks.runner import run_benchmark

__all__ = [
    "FrozenProposalReplayRuntime",
    "aggregate_mode_stats",
    "build_mode_debate_config",
    "compute_paired_comparisons",
    "extract_frozen_proposal_results",
    "extract_run_record",
    "run_benchmark",
    "summarize_numeric",
]
