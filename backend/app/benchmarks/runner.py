"""Controlled three-arm RoboDebate benchmark experiment runner."""

from __future__ import annotations

import asyncio

from app.benchmarks.metrics import (
    aggregate_mode_stats,
    compute_paired_comparisons,
    extract_run_record,
)
from app.benchmarks.modes import (
    FrozenProposalReplayRuntime,
    build_mode_debate_config,
    extract_frozen_proposal_results,
)
from app.orchestration.ports import (
    AgentRuntime,
    ControlPort,
    EventSink,
    JudgeModelPort,
    NavigationPort,
)
from app.orchestration.runner import run_debate
from app.schemas.benchmark import (
    BenchmarkConfig,
    BenchmarkMode,
    BenchmarkResult,
    BenchmarkRunRecord,
)
from app.schemas.common import stable_digest, utc_now
from app.schemas.debate import AgentPhaseResult
from app.schemas.navigation import PathResultAdapter


async def run_benchmark(
    config: BenchmarkConfig,
    runtime: AgentRuntime,
    *,
    judge_model: JudgeModelPort | None = None,
    event_sink: EventSink | None = None,
    control: ControlPort | None = None,
    navigation_port: NavigationPort | None = None,
) -> BenchmarkResult:
    """
    Execute a controlled multi-arm benchmark across configured scenarios, seeds, and modes.

    Includes all successful, degraded, and failed runs without selective filtering.
    """
    started_at = utc_now()
    sem = asyncio.Semaphore(config.max_concurrent_runs)
    records: list[BenchmarkRunRecord] = []

    async def _run_trial(
        scenario_idx: int, trial_idx: int, seed: int | None
    ) -> list[BenchmarkRunRecord]:
        scenario = config.scenarios[scenario_idx]
        trial_records: list[BenchmarkRunRecord] = []
        frozen_for_c: tuple[dict[str, AgentPhaseResult], dict[str, PathResultAdapter]] | None = None

        ordered_modes = list(config.modes)
        if (
            config.reuse_frozen_initial_proposals
            and BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE in ordered_modes
            and BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE in ordered_modes
        ):
            ordered_modes = [
                m for m in ordered_modes if m != BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE
            ] + [BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE]

        for mode in ordered_modes:
            session_id = (
                f"bench_{config.benchmark_id}_{scenario.scenario_id}_t{trial_idx}_{mode.value}"
            )
            run_id = stable_digest(
                config.benchmark_id, scenario.scenario_id, trial_idx, seed, mode.value
            )
            debate_cfg = build_mode_debate_config(
                scenario,
                mode,
                session_id=session_id,
                seed=seed,
                budget_policy=config.budget_policy,
            )

            active_runtime: AgentRuntime = runtime
            reused_flag = False
            if (
                mode == BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE
                and config.reuse_frozen_initial_proposals
                and frozen_for_c is not None
                and frozen_for_c[0]
            ):
                active_runtime = FrozenProposalReplayRuntime(
                    runtime,
                    frozen_for_c[0],
                    frozen_candidates=frozen_for_c[1],
                )
                reused_flag = True

            async with sem:
                debate_result = await run_debate(
                    debate_cfg,
                    active_runtime,
                    event_sink,
                    control,
                    judge_model=judge_model,
                    navigation_port=navigation_port,
                )

            if (
                mode == BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE
                and config.reuse_frozen_initial_proposals
                and debate_result.initial_proposals
            ):
                frozen_for_c = extract_frozen_proposal_results(debate_result)

            rec = extract_run_record(
                run_id=f"run_{run_id}",
                scenario_id=scenario.scenario_id,
                mode=mode,
                trial_index=trial_idx,
                seed=seed,
                result=debate_result,
                reused_initial_proposals=reused_flag,
            )
            trial_records.append(rec)

        return trial_records

    trial_tasks = [
        _run_trial(s_idx, t_idx, seed)
        for s_idx, scen in enumerate(config.scenarios)
        for t_idx, seed in enumerate(scen.seeds)
    ]
    nested_records = await asyncio.gather(*trial_tasks)
    for batch in nested_records:
        records.extend(batch)

    aggregates = {}
    for mode in config.modes:
        mode_runs = [r for r in records if r.mode == mode]
        aggregates[mode] = aggregate_mode_stats(mode, mode_runs)

    comparisons = compute_paired_comparisons(records)
    completed_at = utc_now()

    notes = [
        (
            "Baseline modes (Mode A single-agent and Mode B multi-agent without debate) "
            "intentionally bypass competitive debate."
        ),
        (
            "Configured seeds are recorded for repeatability metadata; LLM calls remain "
            "stochastic unless deterministic fake providers are used."
        ),
    ]
    if config.is_synthetic_fixture:
        notes.append(
            "SYNTHETIC FIXTURE EXPERIMENT: Executed against deterministic test doubles, "
            "not live LLM/M3 services."
        )

    return BenchmarkResult(
        benchmark_id=config.benchmark_id,
        name=config.name,
        budget_policy=config.budget_policy,
        is_synthetic_fixture=config.is_synthetic_fixture,
        manifest={
            "scenarioIds": [s.scenario_id for s in config.scenarios],
            "modes": [m.value for m in config.modes],
            "budgetPolicy": config.budget_policy.value,
            "reuseFrozenInitialProposals": config.reuse_frozen_initial_proposals,
            "totalTrials": sum(len(s.seeds) for s in config.scenarios),
            "totalRuns": len(records),
        },
        runs=records,
        aggregates_by_mode=aggregates,
        paired_comparisons=comparisons,
        started_at=started_at,
        completed_at=completed_at,
        notes=notes,
    )
