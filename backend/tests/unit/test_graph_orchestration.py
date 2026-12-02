"""Unit tests for LangGraph workflow, proposal barriers, debate routing, and failures."""

from __future__ import annotations

from app.orchestration import InProcessControlPort, run_debate
from app.schemas.common import DebatePhase
from app.schemas.judge import JudgeDecisionOutcome
from app.schemas.orchestration import DebateStatus, ExecutionBudgets, StopReason
from tests.fixtures.fake_runtime import FakeAgentRuntime, FakeJudgeModel, RecordingEventSink
from tests.fixtures.scenarios import make_debate_config


async def test_proposal_isolation_and_out_of_order_barrier() -> None:
    """
    Agents cannot see competitor proposals during PROPOSAL, out-of-order completion waits at
    the barrier, and final scoring is completion-order independent.
    """
    cfg1 = make_debate_config(session_id="sess_order_1", agent_count=3)
    rt1 = FakeAgentRuntime(
        delay_by_agent_s={"agent_shortest": 0.04, "agent_safety": 0.01, "agent_fastest": 0.02}
    )
    res1 = await run_debate(
        cfg1, rt1, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )

    cfg2 = make_debate_config(session_id="sess_order_1", agent_count=3)
    rt2 = FakeAgentRuntime(
        delay_by_agent_s={"agent_shortest": 0.01, "agent_safety": 0.05, "agent_fastest": 0.005}
    )
    res2 = await run_debate(
        cfg2, rt2, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )

    prop_reqs = [r for r in rt1.requests_log if r.phase == DebatePhase.PROPOSAL]
    assert len(prop_reqs) == 3
    for req in prop_reqs:
        assert req.own_proposal is None
        assert req.own_candidates == []
        assert req.public_proposals == []
        assert req.public_candidates == []
        assert req.evidence_catalog == {}

    first_arg_idx = next(
        idx for idx, r in enumerate(rt1.requests_log) if r.phase == DebatePhase.ARGUMENT
    )
    assert first_arg_idx == 3
    assert all(len(r.public_proposals) == 3 for r in rt1.requests_log[first_arg_idx:])

    assert [m.argument.message_id for m in res1.messages] == [
        m.argument.message_id for m in res2.messages
    ]
    assert res1.verdict is not None and res2.verdict is not None
    assert [r.candidate_id for r in res1.verdict.ranked_candidates] == [
        r.candidate_id for r in res2.verdict.ranked_candidates
    ]


async def test_bounded_concurrency_enforced() -> None:
    """Parallel Send execution respects max_concurrent_agents."""
    cfg = make_debate_config(
        agent_count=6,
        budgets=ExecutionBudgets(max_concurrent_agents=2, max_rounds=2),
    )
    rt = FakeAgentRuntime(
        delay_by_agent_s={a.agent_id: 0.02 for a in cfg.agents},
        enable_refinement_for_agent=None,
    )
    res = await run_debate(
        cfg, rt, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )
    assert res.status == DebateStatus.COMPLETED
    assert rt.max_observed_concurrency <= 2


async def test_targeted_challenge_routing_and_refinement_lineage() -> None:
    """Challenges route only to target owners; refinement creates linked child keeping original."""
    cfg = make_debate_config(agent_count=3)
    rt = FakeAgentRuntime()
    res = await run_debate(
        cfg, rt, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )

    assert res.status == DebateStatus.COMPLETED
    assert res.rebuttal_satisfied is True
    assert len(res.initial_proposals) == 3
    assert len(res.refined_candidates) == 1

    refined = res.refined_candidates[0]
    assert refined.parent_candidate_id is not None
    assert refined.parent_candidate_id in res.candidates
    assert refined.candidate_id in res.candidates

    r1_rebuttals = [
        r for r in rt.requests_log if r.phase == DebatePhase.REBUTTAL and r.round_number == 1
    ]
    assert [r.agent_config.agent_id for r in r1_rebuttals] == ["agent_fastest"]
    assert all(ch.target_agent_id == "agent_fastest" for ch in r1_rebuttals[0].incoming_challenges)


async def test_insufficient_proposals_degraded_and_failed_outcomes() -> None:
    """Fewer than 2 substantive proposals must not run competitive debate."""
    cfg1 = make_debate_config(agent_count=2)
    rt1 = FakeAgentRuntime(fail_agents_in_proposal={"agent_safety"})
    res1 = await run_debate(
        cfg1, rt1, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )
    assert res1.status == DebateStatus.COMPLETED_DEGRADED
    assert res1.stop_reason == StopReason.INSUFFICIENT_PROPOSALS
    assert res1.rebuttal_satisfied is False
    assert res1.rounds == []
    assert res1.selected_candidate_id is None

    cfg0 = make_debate_config(agent_count=2)
    rt0 = FakeAgentRuntime(fail_agents_in_proposal={"agent_shortest", "agent_safety"})
    res0 = await run_debate(
        cfg0, rt0, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )
    assert res0.status == DebateStatus.FAILED
    assert res0.stop_reason == StopReason.INSUFFICIENT_PROPOSALS


async def test_non_substantive_rebuttal_marks_degraded_and_stops() -> None:
    """Generic statements without challenge links or evidence cannot satisfy Round 1 rebuttal."""
    cfg = make_debate_config(agent_count=3)
    for judge in (FakeJudgeModel(), None):
        runtime = FakeAgentRuntime(non_substantive_rebuttal=True)
        sink = RecordingEventSink()
        result = await run_debate(
            cfg, runtime, sink, InProcessControlPort(), judge_model=judge
        )

        assert result.rebuttal_satisfied is False
        assert result.stop_reason == StopReason.REBUTTAL_FAILED
        assert result.status == DebateStatus.COMPLETED_DEGRADED
        assert result.is_degraded is True
        assert result.verdict is not None
        assert result.verdict.fallback_used is (judge is None)
        assert result.verdict.debate_influenced_outcome is False
        assert result.selected_candidate_id
        assert result.candidates[result.selected_candidate_id].verification.valid
        assert "required evidence-backed rebuttal did not complete" in result.verdict.rationale
        assert sink.event_types.count("judge.verdict") == 1


async def test_no_challenges_triggers_comparative_critique_without_inventing_disputes() -> None:
    """When no disputes arise, comparative critique satisfies Round 1 and reaches consensus."""
    cfg = make_debate_config(agent_count=3)
    rt = FakeAgentRuntime(no_challenges_mode=True, identical_paths=True)
    res = await run_debate(
        cfg, rt, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )

    assert res.status == DebateStatus.COMPLETED
    assert res.stop_reason == StopReason.CONSENSUS
    assert res.rebuttal_satisfied is True
    assert len(res.challenges) == 0
    assert any("Identical path geometry" in note for note in res.notes)


async def test_invalid_claims_quarantined_and_duplicate_challenges_blocked() -> None:
    """Fabricated numeric claims are rejected; duplicate challenges across rounds are blocked."""
    cfg = make_debate_config(agent_count=3, max_rounds=3)
    rt = FakeAgentRuntime(
        inject_invalid_claim_for_agent="agent_shortest",
        emit_duplicate_challenges=True,
        enable_refinement_for_agent="agent_fastest",
    )
    res = await run_debate(
        cfg, rt, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )

    bad_msgs = [
        m
        for m in res.messages
        if m.argument.speaker_id == "agent_shortest"
        and m.argument.phase == DebatePhase.ARGUMENT
    ]
    assert bad_msgs
    assert all(m.status == "quarantined" for m in bad_msgs)
    assert all(c.verified is False for m in bad_msgs for c in m.argument.claims)

    rejected_dups = [ch for ch in res.challenges if ch.status == "rejected"]
    assert len(rejected_dups) >= 1
    assert any(
        "Duplicate challenge signature" in (ch.resolution_note or "") for ch in rejected_dups
    )


async def test_max_rounds_and_budget_exhaustion_and_stale_revision() -> None:
    """Enforce max_rounds ceiling, budget exhaustion, and stale revision filtering."""
    cfg_max = make_debate_config(
        agent_count=3,
        budgets=ExecutionBudgets(max_rounds=2, max_total_model_calls=40),
    )
    rt_max = FakeAgentRuntime(always_request_round=True, emit_duplicate_challenges=False)
    res_max = await run_debate(
        cfg_max, rt_max, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )
    assert len(res_max.rounds) <= 2

    cfg_bud = make_debate_config(
        agent_count=3,
        budgets=ExecutionBudgets(
            max_rounds=4,
            max_total_model_calls=12,
            max_agent_model_calls=6,
            max_judge_calls=2,
        ),
    )
    res_bud = await run_debate(
        cfg_bud,
        FakeAgentRuntime(),
        RecordingEventSink(),
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )
    assert res_bud.budget_ledger.consumed_model_calls <= 12
    assert res_bud.verdict is not None

    cfg_stale = make_debate_config(agent_count=3)
    rt_stale = FakeAgentRuntime(stale_revision_in_proposal={"agent_fastest"})
    res_stale = await run_debate(
        cfg_stale,
        rt_stale,
        RecordingEventSink(),
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )
    assert any(f.code == "STALE_REVISION_CANDIDATE" for f in res_stale.failures)
    assert res_stale.status == DebateStatus.COMPLETED_DEGRADED


async def test_partial_agent_timeout_still_completes_degraded() -> None:
    """One timed-out agent out of 3 is recorded while remaining 2 agents complete debate."""
    cfg = make_debate_config(
        agent_count=3,
        budgets=ExecutionBudgets(per_call_timeout_s=0.05),
    )
    rt = FakeAgentRuntime(timeout_agents_in_proposal={"agent_fastest"})
    res = await run_debate(
        cfg, rt, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )

    assert res.status == DebateStatus.COMPLETED_DEGRADED
    assert res.rebuttal_satisfied is True
    assert any(f.code == "AGENT_TIMEOUT" and f.agent_id == "agent_fastest" for f in res.failures)
    assert res.selected_candidate_id is not None


async def test_deadline_exceeded_and_unhandled_agent_exception() -> None:
    """Enforce execution deadline expiration and isolate unhandled AgentRuntime exceptions."""
    cfg_dl = make_debate_config(
        agent_count=3,
        budgets=ExecutionBudgets(max_duration_s=0.05, per_call_timeout_s=1.0),
    )
    rt_slow = FakeAgentRuntime(
        delay_by_agent_s={"agent_shortest": 0.2, "agent_safety": 0.2, "agent_fastest": 0.2}
    )
    res_dl = await run_debate(
        cfg_dl,
        rt_slow,
        RecordingEventSink(),
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )
    assert res_dl.stop_reason in (StopReason.DEADLINE_EXCEEDED, StopReason.INSUFFICIENT_PROPOSALS)
    assert res_dl.status in (DebateStatus.FAILED, DebateStatus.COMPLETED_DEGRADED)

    class ExplodingAgentRuntime(FakeAgentRuntime):
        async def execute(self, request):
            if request.agent_config.agent_id == "agent_fastest":
                raise RuntimeError("Unexpected adapter explosion")
            return await super().execute(request)

    res_ex = await run_debate(
        make_debate_config(agent_count=3),
        ExplodingAgentRuntime(),
        RecordingEventSink(),
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )
    assert res_ex.status == DebateStatus.COMPLETED_DEGRADED
    assert any(f.code == "AGENT_RUNTIME_EXCEPTION" for f in res_ex.failures)
    assert res_ex.selected_candidate_id is not None


async def test_no_feasible_and_proven_infeasible_end_to_end() -> None:
    """When all routes prove infeasibility or hit constraints, report explicit outcome."""
    cfg_inf = make_debate_config(session_id="e2e_inf", agent_count=2)
    rt_inf = FakeAgentRuntime(
        proven_infeasible_agents={"agent_shortest", "agent_safety"},
        no_challenges_mode=True,
    )
    sink_inf = RecordingEventSink()
    res_inf = await run_debate(
        cfg_inf,
        rt_inf,
        sink_inf,
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )
    assert res_inf.verdict is not None
    assert res_inf.verdict.outcome == JudgeDecisionOutcome.PROVEN_INFEASIBLE
    assert res_inf.selected_candidate_id is None
    assert "judge.started" not in sink_inf.event_types
    assert [event.payload for event in sink_inf.events if event.type == "judge.verdict"] == [
        res_inf.verdict.model_dump(mode="json", by_alias=True)
    ]

    cfg_all_bad = make_debate_config(session_id="e2e_all_bad", agent_count=2)
    rt_bad = FakeAgentRuntime(
        invalid_collision_agents={"agent_shortest", "agent_safety"},
        no_challenges_mode=True,
    )
    sink_bad = RecordingEventSink()
    res_bad = await run_debate(
        cfg_all_bad,
        rt_bad,
        sink_bad,
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )
    assert res_bad.verdict is not None
    assert res_bad.verdict.outcome == JudgeDecisionOutcome.INVALID_CANDIDATES
    assert res_bad.selected_candidate_id is None
    assert [event.payload for event in sink_bad.events if event.type == "judge.verdict"] == [
        res_bad.verdict.model_dump(mode="json", by_alias=True)
    ]
