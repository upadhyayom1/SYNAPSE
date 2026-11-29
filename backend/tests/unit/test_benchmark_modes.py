"""Unit tests for three-arm benchmark execution modes, fairness, and aggregation."""

from __future__ import annotations

from app.benchmarks import run_benchmark
from app.schemas.benchmark import (
    BenchmarkBudgetPolicy,
    BenchmarkConfig,
    BenchmarkMode,
    BenchmarkScenario,
)
from app.schemas.debate import ExecutionStatus
from app.schemas.judge import MissionPreset
from tests.fixtures.fake_runtime import FakeAgentRuntime, FakeJudgeModel
from tests.fixtures.scenarios import make_debate_config


async def test_three_arm_benchmark_fairness_and_aggregation() -> None:
    """Verify Mode A, B, C comparability, frozen proposal reuse, and paired comparison."""
    base = make_debate_config(
        session_id="bench_base", agent_count=3, preset=MissionPreset.EMERGENCY
    )
    scenario = BenchmarkScenario(
        scenario_id="scen_corridor",
        name="Emergency Corridor",
        environment=base.environment,
        robot=base.robot,
        mission=base.mission,
        agents=base.agents,
        judge=base.judge,
        budgets=base.budgets,
        seeds=[101, 202],
    )
    bench_cfg = BenchmarkConfig(
        benchmark_id="bench_01",
        name="Three-Arm Isolation Test",
        scenarios=[scenario],
        budget_policy=BenchmarkBudgetPolicy.MATCHED_BUDGET,
        reuse_frozen_initial_proposals=True,
        is_synthetic_fixture=True,
    )

    res = await run_benchmark(
        bench_cfg,
        FakeAgentRuntime(),
        judge_model=FakeJudgeModel(),
    )

    assert res.is_synthetic_fixture is True
    assert len(res.runs) == 6  # 1 scenario * 2 seeds * 3 modes

    agg_a = res.aggregates_by_mode[BenchmarkMode.MODE_A_SINGLE_AGENT]
    agg_b = res.aggregates_by_mode[BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE]
    agg_c = res.aggregates_by_mode[BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE]

    assert agg_a.is_baseline is True
    assert agg_b.is_baseline is True
    assert agg_c.is_baseline is False

    assert agg_a.total_runs == 2 and agg_a.valid_candidate_rate == 1.0
    assert agg_b.total_runs == 2 and agg_b.valid_candidate_rate == 1.0
    assert agg_c.total_runs == 2 and agg_c.valid_candidate_rate == 1.0

    mode_c_runs = [r for r in res.runs if r.mode == BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE]
    assert all(r.reused_initial_proposals is True for r in mode_c_runs)
    assert all(r.debate_rounds_executed >= 1 for r in mode_c_runs)

    mode_b_runs = [r for r in res.runs if r.mode == BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE]
    assert all(r.debate_rounds_executed == 0 for r in mode_b_runs)

    # Paired comparisons present and accurate
    b_vs_c = next(
        p
        for p in res.paired_comparisons
        if p.baseline_mode == BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE
        and p.treatment_mode == BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE
    )
    assert b_vs_c.paired_trials == 2
    assert b_vs_c.wins == 2
    assert b_vs_c.mean_score_delta is not None and b_vs_c.mean_score_delta > 0.0


async def test_benchmark_includes_failed_runs_and_null_results_honestly() -> None:
    """Failed runs and scenarios with no improvement must never be excluded or fabricated."""
    base = make_debate_config(session_id="bench_fail", agent_count=2)
    scen_ok = BenchmarkScenario(
        scenario_id="scen_tie",
        name="Identical Route Null Improvement",
        environment=base.environment,
        robot=base.robot,
        mission=base.mission,
        agents=base.agents,
        judge=base.judge,
        budgets=base.budgets,
        seeds=[1],
    )
    bench_cfg = BenchmarkConfig(
        benchmark_id="bench_null",
        name="Null Result & Failure Inclusion",
        scenarios=[scen_ok],
        modes=[
            BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE,
            BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE,
        ],
        reuse_frozen_initial_proposals=False,
        is_synthetic_fixture=True,
    )

    # All agents fail in proposal -> both B and C fail, included in rates
    rt_fail = FakeAgentRuntime(fail_agents_in_proposal={"agent_shortest", "agent_safety"})
    res_fail = await run_benchmark(bench_cfg, rt_fail, judge_model=FakeJudgeModel())
    agg_c = res_fail.aggregates_by_mode[BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE]
    assert agg_c.total_runs == 1
    assert agg_c.failed_runs == 1
    assert agg_c.valid_candidate_rate == 0.0
    assert res_fail.runs[0].status == ExecutionStatus.FAILED

    # Identical paths -> 0 score delta (tie reported honestly)
    rt_tie = FakeAgentRuntime(no_challenges_mode=True, identical_paths=True)
    res_tie = await run_benchmark(bench_cfg, rt_tie, judge_model=FakeJudgeModel())
    comp = res_tie.paired_comparisons[0]
    assert comp.ties == 1
    assert comp.mean_score_delta == 0.0
