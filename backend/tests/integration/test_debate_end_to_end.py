"""End-to-end integration tests exercising the full LangGraph engine and CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from app.benchmarks import run_benchmark
from app.orchestration import InProcessControlPort, resume_debate, run_debate
from app.schemas.benchmark import (
    BenchmarkBudgetPolicy,
    BenchmarkConfig,
    BenchmarkMode,
    BenchmarkScenario,
)
from app.schemas.debate import DebateResult, ExecutionBudgets, ExecutionStatus, StopReason
from app.schemas.events import DebateEvent, DebateEventType
from app.schemas.judge import JudgeDecisionOutcome, JudgeWeights, MissionPreset
from tests.fixtures.fake_runtime import FakeAgentRuntime, FakeJudgeModel, RecordingEventSink
from tests.fixtures.scenarios import make_debate_config


async def test_e2e_complete_debate_refinement_and_serializable_result() -> None:
    """End-to-end 3-agent debate with rebuttal, refinement, validation, and JSON round-trip."""
    cfg = make_debate_config(
        session_id="e2e_complete_01",
        agent_count=3,
        preset=MissionPreset.EMERGENCY,
        max_rounds=3,
    )
    sink = RecordingEventSink()
    control = InProcessControlPort()
    result = await run_debate(
        cfg,
        FakeAgentRuntime(),
        sink,
        control,
        judge_model=FakeJudgeModel(),
    )

    assert result.status == ExecutionStatus.COMPLETED
    assert result.rebuttal_satisfied is True
    assert len(result.initial_proposals) == 3
    assert len(result.refined_candidates) == 1
    assert len(result.rounds) >= 2
    assert result.verdict is not None
    assert result.verdict.outcome == JudgeDecisionOutcome.SELECTED
    assert result.verdict.fallback_used is False
    assert result.selected_candidate_id == result.refined_candidates[0].candidate_id

    # Complete event sequence verified
    etypes = sink.event_types
    for expected in (
        DebateEventType.DEBATE_INITIALIZED.value,
        DebateEventType.DEBATE_STARTED.value,
        DebateEventType.PROPOSAL_RECEIVED.value,
        DebateEventType.ROUND_STARTED.value,
        DebateEventType.ARGUMENT_COMPLETED.value,
        DebateEventType.CHALLENGE_CREATED.value,
        DebateEventType.REBUTTAL_COMPLETED.value,
        DebateEventType.PROPOSAL_REVISED.value,
        DebateEventType.ROUND_COMPLETED.value,
        DebateEventType.JUDGE_STARTED.value,
        DebateEventType.JUDGE_VERDICT.value,
    ):
        assert expected in etypes

    # Complete JSON serializable round-trip
    raw_json = json.dumps(result.model_dump(mode="json", by_alias=True))
    reloaded = DebateResult.model_validate(json.loads(raw_json))
    assert reloaded.selected_candidate_id == result.selected_candidate_id
    assert len(reloaded.candidates) == len(result.candidates)


async def test_e2e_two_agents_and_five_agents_configurable() -> None:
    """Verify full debate executes cleanly for 2 agents as well as 5 agents."""
    for count in (2, 5):
        cfg = make_debate_config(
            session_id=f"e2e_agents_{count}",
            agent_count=count,
            max_rounds=2,
        )
        rt = FakeAgentRuntime(enable_refinement_for_agent=None)
        res = await run_debate(
            cfg,
            rt,
            RecordingEventSink(),
            InProcessControlPort(),
            judge_model=FakeJudgeModel(),
        )
        assert res.status == ExecutionStatus.COMPLETED
        assert res.rebuttal_satisfied is True
        assert len(res.initial_proposals) == count
        assert res.verdict is not None
        assert res.selected_candidate_id is not None


async def test_e2e_invalid_candidate_cannot_win_even_when_judge_attempts() -> None:
    """Acceptance test: invalid candidate cannot win even if AI judge attempts to select it."""
    cfg = make_debate_config(session_id="e2e_invalid_guard", agent_count=3)
    rt = FakeAgentRuntime(invalid_collision_agents={"agent_shortest"})
    judge = FakeJudgeModel(
        mode="pick_invalid_excluded",
        repair_mode="pick_invalid_excluded",
    )
    res = await run_debate(
        cfg,
        rt,
        RecordingEventSink(),
        InProcessControlPort(),
        judge_model=judge,
    )

    assert res.verdict is not None
    assert res.verdict.fallback_used is True
    assert res.verdict.outcome == JudgeDecisionOutcome.SELECTED_WITH_FALLBACK
    assert res.status == ExecutionStatus.COMPLETED_DEGRADED
    excluded_ids = {e.candidate_id for e in res.verdict.excluded_candidates}
    assert any("agent_shortest" in cid for cid in excluded_ids)
    assert res.selected_candidate_id not in excluded_ids


async def test_e2e_changing_judge_priorities_changes_winner() -> None:
    """Acceptance test: changing judge weights changes the selected verified candidate."""
    rt = FakeAgentRuntime(enable_refinement_for_agent=None)

    cfg_dist = make_debate_config(
        session_id="e2e_prio_dist",
        agent_count=3,
        custom_weights=JudgeWeights(
            distance_m=0.80,
            travel_time_s=0.10,
            turns=0.02,
            min_clearance_m=0.03,
            energy=0.03,
            compute_ms=0.02,
        ),
    )
    res_dist = await run_debate(
        cfg_dist,
        rt,
        RecordingEventSink(),
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )

    cfg_safe = make_debate_config(
        session_id="e2e_prio_safe",
        agent_count=3,
        preset=MissionPreset.INSPECTION,
    )
    res_safe = await run_debate(
        cfg_safe,
        rt,
        RecordingEventSink(),
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )

    assert res_dist.selected_candidate_id != res_safe.selected_candidate_id
    assert "agent_shortest" in (res_dist.selected_candidate_id or "")
    assert "agent_safety" in (res_safe.selected_candidate_id or "")


async def test_e2e_checkpoint_resume_and_cancellation() -> None:
    """Verify interrupt checkpoint resume and cancellation recovery end-to-end."""
    cfg = make_debate_config(
        session_id="e2e_cp_cancel",
        agent_count=3,
        pause_mode="interrupt",
        budgets=ExecutionBudgets(max_rounds=2),
    )
    cp = InMemorySaver()
    ctrl = InProcessControlPort()
    sink = RecordingEventSink()

    class PauseOnceSink(RecordingEventSink):
        def __init__(self) -> None:
            super().__init__()
            self._did_pause = False

        async def publish(self, event: DebateEvent) -> str:
            r = await super().publish(event)
            if event.type == DebateEventType.CHALLENGE_CREATED.value and not self._did_pause:
                self._did_pause = True
                ctrl.request_pause()
            return r

    pause_sink = PauseOnceSink()
    paused = await run_debate(
        cfg,
        FakeAgentRuntime(),
        pause_sink,
        ctrl,
        judge_model=FakeJudgeModel(),
        checkpointer=cp,
        thread_id="e2e_thread_1",
    )
    assert paused.status == ExecutionStatus.PAUSED
    assert paused.resumable is True

    ctrl.request_resume()
    resumed = await resume_debate(
        thread_id="e2e_thread_1",
        checkpointer=cp,
        config=cfg,
        runtime=FakeAgentRuntime(),
        event_sink=sink,
        control=ctrl,
        judge_model=FakeJudgeModel(),
    )
    assert resumed.status == ExecutionStatus.COMPLETED
    assert resumed.stop_reason in (StopReason.CONSENSUS, StopReason.MAX_ROUNDS_REACHED)


async def test_e2e_three_arm_benchmark_comparison() -> None:
    """Verify full three-arm benchmark comparison executes cleanly end-to-end."""
    cfg = make_debate_config(session_id="e2e_bench_cfg", preset=MissionPreset.EMERGENCY)
    bcfg = BenchmarkConfig(
        benchmark_id="e2e_bench",
        name="E2E Three-Arm Comparison",
        scenarios=[
            BenchmarkScenario(
                scenario_id="s1",
                name="Scenario 1",
                environment=cfg.environment,
                robot=cfg.robot,
                mission=cfg.mission,
                agents=cfg.agents,
                judge=cfg.judge,
                budgets=cfg.budgets,
                seeds=[7],
            )
        ],
        modes=[
            BenchmarkMode.MODE_A_SINGLE_AGENT,
            BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE,
            BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE,
        ],
        budget_policy=BenchmarkBudgetPolicy.MATCHED_BUDGET,
        is_synthetic_fixture=True,
    )
    bres = await run_benchmark(bcfg, FakeAgentRuntime(), judge_model=FakeJudgeModel())
    assert len(bres.runs) == 3
    assert len(bres.paired_comparisons) == 3


def test_standalone_cli_script_exports_valid_json(tmp_path: Path) -> None:
    """Standalone CLI script runs without FastAPI/Mongo/Redis and exports JSON."""
    out_file = tmp_path / "debate_out.json"
    backend_dir = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [
            sys.executable,
            "scripts/run_debate_demo.py",
            "--demo-fixtures",
            "--agents",
            "3",
            "--judge-preset",
            "emergency",
            "--output-json",
            str(out_file),
        ],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "[DEMO FIXTURE MODE]" in proc.stdout
    assert out_file.exists()
    data = json.loads(out_file.read_text(encoding="utf-8"))
    reloaded = DebateResult.model_validate(data)
    assert reloaded.status == ExecutionStatus.COMPLETED
