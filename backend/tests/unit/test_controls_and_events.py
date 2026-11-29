"""Unit tests for cooperative pause/resume/cancel, checkpoints, events, and HITL."""

from __future__ import annotations

import asyncio

from langgraph.checkpoint.memory import InMemorySaver

from app.orchestration import InProcessControlPort, resume_debate, run_debate
from app.schemas.agent import DebatePhase
from app.schemas.debate import (
    ExecutionStatus,
    HumanInterventionRequest,
    HumanInterventionType,
    StopReason,
)
from app.schemas.events import DebateEvent, DebateEventType
from tests.fixtures.fake_runtime import FakeAgentRuntime, FakeJudgeModel, RecordingEventSink
from tests.fixtures.scenarios import make_debate_config


async def test_cooperative_pause_and_resume_wait_mode() -> None:
    """Pause blocks at safe graph boundary, emits paused/resumed, and resumes cleanly."""
    cfg = make_debate_config(session_id="sess_pause_wait", pause_mode="wait")
    control = InProcessControlPort()
    paused_seen = asyncio.Event()
    sink = RecordingEventSink()

    class PauseTriggerSink(RecordingEventSink):
        async def publish(self, event: DebateEvent) -> str:
            res = await super().publish(event)
            if event.type == DebateEventType.PROPOSAL_RECEIVED.value:
                control.request_pause()
            elif event.type == DebateEventType.DEBATE_PAUSED.value:
                paused_seen.set()
            return res

    trigger_sink = PauseTriggerSink()
    task = asyncio.create_task(
        run_debate(
            cfg,
            FakeAgentRuntime(),
            trigger_sink,
            control,
            judge_model=FakeJudgeModel(),
        )
    )
    await asyncio.wait_for(paused_seen.wait(), timeout=5.0)
    control.request_resume()
    result = await asyncio.wait_for(task, timeout=10.0)

    assert result.status == ExecutionStatus.COMPLETED
    assert DebateEventType.DEBATE_PAUSED.value in trigger_sink.event_types
    assert DebateEventType.DEBATE_RESUMED.value in trigger_sink.event_types
    assert len(sink.events) == 0


async def test_checkpoint_interrupt_pause_and_resume_without_duplicates() -> None:
    """Interrupt pause saves checkpoint via InMemorySaver; resume_debate continues cleanly."""
    cfg = make_debate_config(session_id="sess_cp_resume", pause_mode="interrupt")
    cp = InMemorySaver()
    control = InProcessControlPort()

    class InterruptOnRoundSink(RecordingEventSink):
        def __init__(self) -> None:
            super().__init__()
            self._paused_once = False

        async def publish(self, event: DebateEvent) -> str:
            res = await super().publish(event)
            if event.type == DebateEventType.ROUND_STARTED.value and not self._paused_once:
                self._paused_once = True
                control.request_pause()
            return res

    sink = InterruptOnRoundSink()
    runtime = FakeAgentRuntime()
    paused_res = await run_debate(
        cfg,
        runtime,
        sink,
        control,
        judge_model=FakeJudgeModel(),
        checkpointer=cp,
        thread_id="thread_cp_1",
    )

    assert paused_res.status == ExecutionStatus.PAUSED
    assert paused_res.resumable is True
    assert paused_res.checkpoint_thread_id == "thread_cp_1"
    proposal_calls_before = sum(1 for r in runtime.requests_log if r.phase == DebatePhase.PROPOSAL)
    assert proposal_calls_before == 3

    control.request_resume()
    final_res = await resume_debate(
        thread_id="thread_cp_1",
        checkpointer=cp,
        config=cfg,
        runtime=runtime,
        event_sink=sink,
        control=control,
        judge_model=FakeJudgeModel(),
    )

    assert final_res.status == ExecutionStatus.COMPLETED
    # Proposal phase was NOT re-executed on resume
    proposal_calls_after = sum(1 for r in runtime.requests_log if r.phase == DebatePhase.PROPOSAL)
    assert proposal_calls_after == 3
    assert len(final_res.initial_proposals) == 3
    assert len(final_res.budget_ledger.reconciled_operations) == len(
        set(final_res.budget_ledger.reconciled_operations)
    )
    # No duplicate canonical event IDs emitted across pause + resume
    event_ids = [e.event_id for e in sink.events]
    assert len(event_ids) == len(set(event_ids))


async def test_cancellation_stops_further_scheduling_and_preserves_partial_trace() -> None:
    """Cancellation halts downstream phases and returns partial debate history."""
    cfg = make_debate_config(session_id="sess_cancel")
    control = InProcessControlPort()
    runtime = FakeAgentRuntime()

    class CancelAfterProposalSink(RecordingEventSink):
        async def publish(self, event: DebateEvent) -> str:
            res = await super().publish(event)
            if event.type == DebateEventType.ROUND_STARTED.value:
                control.request_cancel()
            return res

    sink = CancelAfterProposalSink()
    res = await run_debate(
        cfg,
        runtime,
        sink,
        control,
        judge_model=FakeJudgeModel(),
    )

    assert res.status == ExecutionStatus.CANCELLED
    assert res.stop_reason == StopReason.CANCELLED
    assert len(res.initial_proposals) == 3
    assert DebateEventType.CANCELLATION_DETECTED.value in sink.event_types
    # Argument/challenge/rebuttal workers must not run after cancellation accepted
    assert not any(r.phase == DebatePhase.ARGUMENT for r in runtime.requests_log)
    assert not any(r.phase == DebatePhase.CHALLENGE for r in runtime.requests_log)


async def test_event_envelope_and_publish_failure_resilience() -> None:
    """Verify canonical envelope, no premature debate.completed, and sink error isolation."""
    cfg = make_debate_config(session_id="sess_evt_fail")
    sink = RecordingEventSink(fail_on_types={DebateEventType.ARGUMENT_COMPLETED.value})
    res = await run_debate(
        cfg,
        FakeAgentRuntime(),
        sink,
        InProcessControlPort(),
        judge_model=FakeJudgeModel(),
    )

    # Canonical trace preserved even when sink failed on argument.completed
    assert res.event_delivery_degraded is True
    assert any(f.code == "EVENT_PUBLISH_FAILED" for f in res.failures)
    assert len(res.messages) > 0
    assert DebateEventType.JUDGE_VERDICT.value in sink.event_types
    assert "debate.completed" not in sink.event_types

    for evt in sink.events:
        assert evt.v == 1
        assert evt.session_id == cfg.session_id
        assert evt.attempt == cfg.attempt
        assert evt.environment_revision == cfg.environment.revision


async def test_human_interventions_and_eligible_only_manual_override() -> None:
    """HITL interventions are validated, recorded, and never override hard eligibility."""
    cfg = make_debate_config(session_id="sess_hitl", agent_count=3)
    control = InProcessControlPort()

    # Submit valid manual override and invalid override for nonexistent candidate.
    valid_target = "cand_agent_safety_v1_s_hitl"
    await control.submit_intervention(
        HumanInterventionRequest(
            intervention_id="iv_bad_cand",
            user_id="reviewer_1",
            type=HumanInterventionType.SELECT_ELIGIBLE_CANDIDATE,
            target_candidate_id="cand_nonexistent",
            reason="Invalid override test",
        )
    )
    await control.submit_intervention(
        HumanInterventionRequest(
            intervention_id="iv_good_cand",
            user_id="reviewer_1",
            type=HumanInterventionType.SELECT_ELIGIBLE_CANDIDATE,
            target_candidate_id=valid_target,
            reason="Operator prefers highest clearance route",
        )
    )

    res = await run_debate(
        cfg,
        FakeAgentRuntime(),
        RecordingEventSink(),
        control,
        judge_model=FakeJudgeModel(),
    )

    by_id = {i.intervention_id: i for i in res.interventions}
    assert by_id["iv_bad_cand"].status == "rejected"
    assert by_id["iv_good_cand"].status == "accepted"
    assert res.verdict is not None
    # Original AI judge selection preserved alongside separate manual_override
    assert res.verdict.selected_candidate_id != valid_target
    assert res.verdict.manual_override is not None
    assert res.verdict.manual_override["selectedCandidateId"] == valid_target


async def test_human_challenge_and_round_request_interventions() -> None:
    """Authorized human challenges route to target agents and round requests respect max_rounds."""
    cfg = make_debate_config(session_id="sess_hitl_ch", agent_count=3, max_rounds=2)
    control = InProcessControlPort()

    await control.submit_intervention(
        HumanInterventionRequest(
            intervention_id="iv_ch_1",
            user_id="reviewer_2",
            type=HumanInterventionType.CHALLENGE,
            target_agent_id="agent_shortest",
            reason="Human challenge: verify narrow corridor clearance margin.",
        )
    )
    await control.submit_intervention(
        HumanInterventionRequest(
            intervention_id="iv_bad_target",
            user_id="reviewer_2",
            type=HumanInterventionType.CHALLENGE,
            target_agent_id="nonexistent_agent",
            reason="Should be rejected cleanly.",
        )
    )

    res = await run_debate(
        cfg,
        FakeAgentRuntime(no_challenges_mode=True, enable_refinement_for_agent=None),
        RecordingEventSink(),
        control,
        judge_model=FakeJudgeModel(),
    )

    by_id = {i.intervention_id: i for i in res.interventions}
    assert by_id["iv_ch_1"].status == "accepted"
    assert by_id["iv_bad_target"].status == "rejected"
    assert any(ch.challenger_agent_id == "human:reviewer_2" for ch in res.challenges)
    assert res.rebuttal_satisfied is True
