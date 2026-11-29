"""Benchmark run metric extraction, aggregation, and paired arm comparison."""

from __future__ import annotations

import math
import statistics

from app.schemas.benchmark import (
    BenchmarkMode,
    BenchmarkRunRecord,
    MetricSummaryStats,
    ModeAggregateStats,
    PairedComparison,
)
from app.schemas.orchestration import DebateResult, DebateStatus


def extract_run_record(
    *,
    run_id: str,
    scenario_id: str,
    mode: BenchmarkMode,
    trial_index: int,
    seed: int | None,
    result: DebateResult,
    reused_initial_proposals: bool = False,
) -> BenchmarkRunRecord:
    """Extract factual per-run metrics from a DebateResult without fabricating missing values."""
    verdict = result.verdict
    selected_id = result.selected_candidate_id
    selected_cand = result.candidates.get(selected_id) if selected_id else None

    selected_score: float | None = None
    if verdict is not None and selected_id is not None:
        for item in verdict.ranked_candidates:
            if item.candidate_id == selected_id:
                selected_score = item.total_score
                break

    metrics = (
        selected_cand.verification.metrics
        if selected_cand is not None and selected_cand.verification is not None
        else None
    )
    valid_found = (
        selected_cand is not None
        and selected_cand.verification is not None
        and selected_cand.verification.valid
    )

    err_msgs = [f.message for f in result.failures]
    error_summary = "; ".join(err_msgs[:3]) if err_msgs else None

    accepted_revisions = sum(
        1
        for cand in result.candidates.values()
        if cand.parent_candidate_id is not None
        and cand.verification is not None
        and cand.verification.valid
    )

    return BenchmarkRunRecord(
        run_id=run_id,
        scenario_id=scenario_id,
        mode=mode,
        trial_index=trial_index,
        seed=seed,
        is_baseline=(mode != BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE),
        session_id=result.session_id,
        status=result.status,
        verdict_outcome=verdict.outcome if verdict is not None else None,
        stop_reason=result.stop_reason,
        is_degraded=result.is_degraded,
        valid_candidate_found=valid_found,
        constraint_satisfied=valid_found,
        selected_candidate_id=selected_id,
        selected_score=selected_score,
        distance_m=metrics.distance_m if metrics is not None else None,
        travel_time_s=metrics.travel_time_s if metrics is not None else None,
        energy=metrics.energy if metrics is not None else None,
        turns=metrics.turns if metrics is not None else None,
        min_clearance_m=metrics.min_clearance_m if metrics is not None else None,
        planner_compute_ms=metrics.compute_ms if metrics is not None else None,
        end_to_end_latency_ms=result.duration_ms,
        model_calls=result.budget_ledger.consumed_model_calls,
        tool_calls=result.budget_ledger.consumed_tool_calls,
        input_tokens=result.budget_ledger.consumed_input_tokens,
        output_tokens=result.budget_ledger.consumed_output_tokens,
        total_tokens=result.budget_ledger.consumed_total_tokens,
        tokens_available=result.budget_ledger.tokens_available,
        provider_failures=len(result.failures),
        judge_fallback_used=bool(verdict.fallback_used) if verdict is not None else False,
        debate_rounds_executed=len(result.rounds),
        accepted_revisions=accepted_revisions,
        reused_initial_proposals=reused_initial_proposals,
        error_message=error_summary,
    )


def summarize_numeric(values: list[float]) -> MetricSummaryStats:
    """Compute summary statistics over finite numeric observations."""
    finite_vals = [v for v in values if math.isfinite(v)]
    if not finite_vals:
        return MetricSummaryStats(count=0)
    return MetricSummaryStats(
        count=len(finite_vals),
        mean=statistics.fmean(finite_vals),
        median=statistics.median(finite_vals),
        stddev=statistics.stdev(finite_vals) if len(finite_vals) > 1 else 0.0,
        minimum=min(finite_vals),
        maximum=max(finite_vals),
    )


def aggregate_mode_stats(
    mode: BenchmarkMode,
    runs: list[BenchmarkRunRecord],
) -> ModeAggregateStats:
    """Aggregate all runs for a benchmark mode, honestly including degraded and failed runs."""
    total = len(runs)
    successful = sum(1 for r in runs if r.status == DebateStatus.COMPLETED)
    degraded = sum(1 for r in runs if r.status == DebateStatus.COMPLETED_DEGRADED)
    failed = sum(1 for r in runs if r.status in (DebateStatus.FAILED, DebateStatus.CANCELLED))

    valid_rate = (sum(1 for r in runs if r.valid_candidate_found) / total) if total else 0.0
    constraint_rate = (sum(1 for r in runs if r.constraint_satisfied) / total) if total else 0.0
    fallback_rate = (sum(1 for r in runs if r.judge_fallback_used) / total) if total else 0.0

    return ModeAggregateStats(
        mode=mode,
        is_baseline=(mode != BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE),
        total_runs=total,
        successful_runs=successful,
        degraded_runs=degraded,
        failed_runs=failed,
        valid_candidate_rate=valid_rate,
        constraint_satisfaction_rate=constraint_rate,
        judge_fallback_rate=fallback_rate,
        score_stats=summarize_numeric(
            [r.selected_score for r in runs if r.selected_score is not None]
        ),
        distance_stats=summarize_numeric([r.distance_m for r in runs if r.distance_m is not None]),
        travel_time_stats=summarize_numeric(
            [r.travel_time_s for r in runs if r.travel_time_s is not None]
        ),
        energy_stats=summarize_numeric([r.energy for r in runs if r.energy is not None]),
        turns_stats=summarize_numeric([float(r.turns) for r in runs if r.turns is not None]),
        clearance_stats=summarize_numeric(
            [r.min_clearance_m for r in runs if r.min_clearance_m is not None]
        ),
        planner_compute_stats=summarize_numeric(
            [r.planner_compute_ms for r in runs if r.planner_compute_ms is not None]
        ),
        latency_ms_stats=summarize_numeric([r.end_to_end_latency_ms for r in runs]),
        model_calls_stats=summarize_numeric([float(r.model_calls) for r in runs]),
        tool_calls_stats=summarize_numeric([float(r.tool_calls) for r in runs]),
        total_tokens_stats=summarize_numeric(
            [
                float(r.total_tokens)
                for r in runs
                if r.tokens_available and r.total_tokens is not None
            ]
        ),
    )


def compute_paired_comparisons(runs: list[BenchmarkRunRecord]) -> list[PairedComparison]:
    """Compute paired trial comparisons across available benchmark arms."""
    by_key: dict[tuple[str, int, int | None, BenchmarkMode], BenchmarkRunRecord] = {
        (r.scenario_id, r.trial_index, r.seed, r.mode): r for r in runs
    }
    trial_keys = sorted({(r.scenario_id, r.trial_index, r.seed) for r in runs})
    present_modes = {r.mode for r in runs}

    pairs: list[tuple[BenchmarkMode, BenchmarkMode]] = [
        (BenchmarkMode.MODE_A_SINGLE_AGENT, BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE),
        (BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE, BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE),
        (BenchmarkMode.MODE_A_SINGLE_AGENT, BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE),
    ]

    comparisons: list[PairedComparison] = []
    for base_mode, treat_mode in pairs:
        if base_mode not in present_modes or treat_mode not in present_modes:
            continue

        paired_trials = 0
        score_deltas: list[float] = []
        dist_deltas: list[float] = []
        time_deltas: list[float] = []
        clr_deltas: list[float] = []
        lat_deltas: list[float] = []
        call_deltas: list[float] = []
        wins = losses = ties = 0

        for scen_id, trial_idx, seed in trial_keys:
            b_rec = by_key.get((scen_id, trial_idx, seed, base_mode))
            t_rec = by_key.get((scen_id, trial_idx, seed, treat_mode))
            if b_rec is None or t_rec is None:
                continue
            paired_trials += 1
            lat_deltas.append(t_rec.end_to_end_latency_ms - b_rec.end_to_end_latency_ms)
            call_deltas.append(float(t_rec.model_calls - b_rec.model_calls))

            if b_rec.selected_score is not None and t_rec.selected_score is not None:
                delta = t_rec.selected_score - b_rec.selected_score
                score_deltas.append(delta)
                if delta > 1e-6:
                    wins += 1
                elif delta < -1e-6:
                    losses += 1
                else:
                    ties += 1

            if b_rec.distance_m is not None and t_rec.distance_m is not None:
                dist_deltas.append(t_rec.distance_m - b_rec.distance_m)
            if b_rec.travel_time_s is not None and t_rec.travel_time_s is not None:
                time_deltas.append(t_rec.travel_time_s - b_rec.travel_time_s)
            if b_rec.min_clearance_m is not None and t_rec.min_clearance_m is not None:
                clr_deltas.append(t_rec.min_clearance_m - b_rec.min_clearance_m)

        comparisons.append(
            PairedComparison(
                baseline_mode=base_mode,
                treatment_mode=treat_mode,
                paired_trials=paired_trials,
                comparable_scored_pairs=len(score_deltas),
                mean_score_delta=statistics.fmean(score_deltas) if score_deltas else None,
                median_score_delta=statistics.median(score_deltas) if score_deltas else None,
                wins=wins,
                losses=losses,
                ties=ties,
                mean_distance_delta_m=statistics.fmean(dist_deltas) if dist_deltas else None,
                mean_travel_time_delta_s=statistics.fmean(time_deltas) if time_deltas else None,
                mean_clearance_delta_m=statistics.fmean(clr_deltas) if clr_deltas else None,
                mean_latency_overhead_ms=statistics.fmean(lat_deltas) if lat_deltas else None,
                mean_model_call_overhead=statistics.fmean(call_deltas) if call_deltas else None,
            )
        )

    return comparisons
