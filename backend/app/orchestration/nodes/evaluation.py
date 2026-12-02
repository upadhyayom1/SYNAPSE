"""Round decision, deterministic evaluation, AI judge, degraded handling, and finalization nodes."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from langgraph.runtime import Runtime

from app.evaluation.ranking import evaluate_candidates
from app.judge.policy import build_deterministic_fallback_verdict, build_no_candidate_verdict
from app.orchestration.budgets import (
    available_model_calls,
    make_operation_id,
    reconcile_operation_usage,
)
from app.orchestration.conditions import decide_round_continuation
from app.orchestration.nodes.common import (
    build_emitter,
    check_boundary_control,
    emitter_state_patch,
)
from app.orchestration.state import (
    DebateGraphState,
    GraphRuntimeContext,
    parse_config,
    parse_ledger,
)
from app.schemas.common import DebatePhase, utc_now
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import JudgeDecisionOutcome, JudgeVerdict
from app.schemas.navigation import PathResultAdapter
from app.schemas.orchestration import (
    AgentFailureRecord,
    ChallengeRecord,
    DebateRound,
    ExperimentMode,
    OrchestrationPhase,
    RecordedArgument,
    StopReason,
)


async def decide_round_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Evaluate adaptive round continuation or termination and finalize round summary."""
    emitter = build_emitter(state, runtime)
    current_round = state["round"]
    now = utc_now()

    abort, ctrl_patch = await check_boundary_control(
        state,
        runtime,
        phase=OrchestrationPhase.ROUND_DECISION,
    )
    if abort:
        continue_decision = False
        stop_reason = StopReason(ctrl_patch.get("stop_reason", StopReason.CANCELLED.value))
        reason_text = "Execution stopped by control or deadline check."
    else:
        continue_decision, stop_reason, reason_text = decide_round_continuation(state, now=now)

    round_msgs = [
        m
        for m in state.get("messages", [])
        if int(m.get("argument", m).get("round_number", m.get("round", 0))) == current_round
    ]
    arg_ids = [
        str(m.get("argument", m)["message_id"])
        for m in round_msgs
        if m.get("argument", m).get("phase") == DebatePhase.ARGUMENT.value
    ]
    reb_ids = [
        str(m.get("argument", m)["message_id"])
        for m in round_msgs
        if m.get("argument", m).get("phase") == DebatePhase.REBUTTAL.value
    ]
    ch_ids = [
        k
        for k, v in state.get("challenges", {}).items()
        if int(v.get("round_number", v.get("round", 0))) == current_round
        and v.get("status") != "rejected"
    ]
    refined_ids = [
        k
        for k, v in state.get("candidates", {}).items()
        if v.get("parent_candidate_id") is not None
        and any(
            int(rr.get("round_number", rr.get("round", 0))) == current_round
            and rr.get("agent_id") == v.get("agent_id")
            for rr in state.get("refinement_requests", [])
        )
    ]
    all_ch = list(state.get("challenges", {}).values())
    open_cnt = sum(1 for c in all_ch if c.get("status") == "open")
    resolved_cnt = sum(1 for c in all_ch if c.get("status") in ("resolved", "conceded"))

    started_at_str = state.get("active_round_started_at") or now.isoformat()
    round_rec = DebateRound(
        round_number=current_round,
        started_at=datetime.fromisoformat(started_at_str),
        completed_at=now,
        argument_message_ids=arg_ids,
        challenge_ids=ch_ids,
        rebuttal_message_ids=reb_ids,
        refined_candidate_ids=refined_ids,
        open_issues_count=open_cnt,
        resolved_issues_count=resolved_cnt,
        continue_decision=continue_decision,
        decision_reason=reason_text,
    )

    await emitter.emit(
        event_type=DebateEventType.ROUND_COMPLETED.value,
        round_num=current_round,
        phase=OrchestrationPhase.ROUND_DECISION,
        logical_key=f"round_done_{current_round}",
        payload={
            "round": current_round,
            "continueDecision": continue_decision,
            "stopReason": stop_reason.value if stop_reason else None,
            "decisionReason": reason_text,
            "openIssuesCount": open_cnt,
            "resolvedIssuesCount": resolved_cnt,
        },
    )

    patch: dict[str, Any] = {
        "phase": OrchestrationPhase.ROUND_DECISION.value,
        "rounds": [round_rec.model_dump(mode="json")],
        "stop_reason": stop_reason.value if stop_reason else state.get("stop_reason"),
    }
    for k, v in ctrl_patch.items():
        if k not in ("phase", "stop_reason"):
            patch[k] = v
    patch.update(emitter_state_patch(emitter))
    return patch


def route_after_round_decision(state: DebateGraphState) -> str:
    """Route to next debate round, evaluation/judge, or finalization."""
    stop_reason = state.get("stop_reason")
    if stop_reason is None:
        return "round_start"
    if stop_reason == StopReason.CANCELLED.value:
        return "finalize"
    return "evaluation"


async def evaluation_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Run deterministic candidate eligibility filtering, normalization, scoring, and ranking."""
    config = parse_config(state)
    env_rev = config.environment_summary.environment_revision
    candidates = {
        k: PathResultAdapter.model_validate(v) for k, v in state.get("candidates", {}).items()
    }
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    failures = [AgentFailureRecord.model_validate(f) for f in state.get("failures", [])]

    summary = evaluate_candidates(
        candidates,
        evidence_store,
        config.judge,
        expected_revision=env_rev,
        environment_summary=config.environment_summary,
        failures=failures,
    )

    serialized_summary = {
        "eligible_ids": [c.candidate_id for c in summary.eligible_candidates],
        "ranked_candidates": [r.model_dump(mode="json") for r in summary.ranked_candidates],
        "excluded_candidates": [e.model_dump(mode="json") for e in summary.excluded_candidates],
        "no_eligible_outcome": (
            summary.no_eligible_outcome.value if summary.no_eligible_outcome else None
        ),
        "no_eligible_reason": summary.no_eligible_reason,
    }

    patch: dict[str, Any] = {
        "phase": OrchestrationPhase.EVALUATION.value,
        "evaluation_summary": serialized_summary,
    }
    if not summary.eligible_candidates:
        verdict = build_no_candidate_verdict(
            summary,
            config.judge,
            environment_revision=env_rev,
        )
        patch["verdict"] = verdict.model_dump(mode="json")
        emitter = build_emitter(state, runtime)
        await emitter.emit(
            event_type=DebateEventType.JUDGE_VERDICT.value,
            round_num=state["round"],
            phase=OrchestrationPhase.EVALUATION,
            logical_key="judge_verdict",
            payload=verdict.model_dump(mode="json", by_alias=True),
        )
        patch.update(emitter_state_patch(emitter))
        if state.get("stop_reason") is None:
            patch["stop_reason"] = StopReason.NO_ELIGIBLE_CANDIDATES.value
    return patch


def route_after_evaluation(state: DebateGraphState) -> str:
    """Proceed to AI judge when eligible candidates exist, else finalize no-candidate verdict."""
    summary = state.get("evaluation_summary") or {}
    if summary.get("eligible_ids"):
        return "judge"
    return "finalize"


async def judge_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Invoke the separate AI judge, validate verdict, repair if needed, or fall back."""
    from app.judge.judge import JudgeEvaluator

    abort, ctrl_patch = await check_boundary_control(
        state,
        runtime,
        phase=OrchestrationPhase.JUDGE,
    )
    if abort and ctrl_patch.get("stop_reason") != StopReason.DEADLINE_EXCEEDED.value:
        return ctrl_patch

    # Preserve any control events recorded before the scoring-only deadline fallback.
    config = parse_config(state)
    ledger = parse_ledger(state)
    emitter = build_emitter({**state, **ctrl_patch}, runtime)
    env_rev = config.environment_summary.environment_revision

    candidates = {
        k: PathResultAdapter.model_validate(v) for k, v in state.get("candidates", {}).items()
    }
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    messages = [RecordedArgument.model_validate(m) for m in state.get("messages", [])]
    challenges = [ChallengeRecord.model_validate(c) for c in state.get("challenges", {}).values()]
    failures = [AgentFailureRecord.model_validate(f) for f in state.get("failures", [])]

    summary = evaluate_candidates(
        candidates,
        evidence_store,
        config.judge,
        expected_revision=env_rev,
        environment_summary=config.environment_summary,
        failures=failures,
    )

    await emitter.emit(
        event_type=DebateEventType.JUDGE_STARTED.value,
        round_num=state["round"],
        phase=OrchestrationPhase.JUDGE,
        logical_key="judge_started",
        payload={
            "eligibleCount": len(summary.ranked_candidates),
            "excludedCount": len(summary.excluded_candidates),
            "preset": config.judge.preset.value,
        },
    )

    rem_judge_calls = max(
        0,
        min(
            config.budgets.max_judge_calls - ledger.consumed_judge_calls,
            available_model_calls(ledger, config.budgets, reserve_judge_calls=False),
        ),
    )
    remaining_s = (datetime.fromisoformat(state["deadline_at"]) - utc_now()).total_seconds()
    incomplete_rebuttal = (
        config.experiment_mode == ExperimentMode.COMPETITIVE_DEBATE
        and config.budgets.require_rebuttal_round
        and not state.get("rebuttal_satisfied", False)
    )
    if abort or remaining_s <= 0:
        verdict = build_deterministic_fallback_verdict(
            summary,
            candidates,
            config.judge,
            environment_revision=env_rev,
            fallback_reason="The mission deadline expired before the AI judge could evaluate.",
        )
    else:
        verdict = await JudgeEvaluator(runtime.context.judge_model).decide(
            config=config,
            summary=summary,
            candidates=candidates,
            evidence_store=evidence_store,
            messages=messages,
            challenges=challenges,
            remaining_judge_budget=rem_judge_calls,
            timeout_s=remaining_s,
        )
    if incomplete_rebuttal:
        verdict = verdict.model_copy(update={
            "rationale": "The required evidence-backed rebuttal did not complete. "
            "This assessment uses verified routes and the available debate record. "
            + verdict.rationale,
            "debate_influenced_outcome": False,
            "debate_influence_summary": "The debate stopped before a substantive rebuttal.",
        })

    judge_op_id = make_operation_id(
        config.session_id,
        config.attempt,
        OrchestrationPhase.JUDGE,
        state["round"],
        "judge",
    )
    failed_judge = (
        1
        if verdict.fallback_used and verdict.judge_usage.model_calls > 0
        else len(verdict.validation_errors)
    )
    ledger = reconcile_operation_usage(
        ledger,
        operation_id=judge_op_id,
        agent_id="judge",
        usage=verdict.judge_usage,
        failed_model_calls=failed_judge,
        is_judge=True,
    )

    await emitter.emit(
        event_type=DebateEventType.JUDGE_VERDICT.value,
        round_num=state["round"],
        phase=OrchestrationPhase.JUDGE,
        logical_key="judge_verdict",
        payload=verdict.model_dump(mode="json", by_alias=True),
    )

    patch: dict[str, Any] = {
        "phase": OrchestrationPhase.JUDGE.value,
        "budget_ledger": ledger.model_dump(mode="json"),
        "verdict": verdict.model_dump(mode="json"),
    }
    if (
        config.experiment_mode != ExperimentMode.COMPETITIVE_DEBATE
        and state.get("stop_reason") is None
    ):
        patch["stop_reason"] = StopReason.BASELINE_COMPLETED.value

    for k, v in ctrl_patch.items():
        if k != "phase":
            patch[k] = v
    if incomplete_rebuttal or verdict.fallback_used:
        patch["is_degraded"] = True
    if verdict.fallback_used:
        patch["degraded_reasons"] = [
            *patch.get("degraded_reasons", []),
            f"AI judge degraded to deterministic fallback: {verdict.fallback_reason}",
        ]
    patch.update(emitter_state_patch(emitter))
    return patch


async def degraded_insufficient_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Produce explicit degraded/failed outcome when <2 substantive proposals survive barrier."""
    config = parse_config(state)
    emitter = build_emitter(state, runtime)
    env_rev = config.environment_summary.environment_revision
    candidates = {
        k: PathResultAdapter.model_validate(v) for k, v in state.get("candidates", {}).items()
    }
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    failures = [AgentFailureRecord.model_validate(f) for f in state.get("failures", [])]

    summary = evaluate_candidates(
        candidates,
        evidence_store,
        config.judge,
        expected_revision=env_rev,
        environment_summary=config.environment_summary,
        failures=failures,
    )

    reason = (
        "; ".join(state.get("degraded_reasons", []))
        or "Insufficient substantive proposals survived the proposal barrier."
    )
    verdict = JudgeVerdict(
        outcome=(
            summary.no_eligible_outcome
            if not summary.ranked_candidates and summary.no_eligible_outcome is not None
            else JudgeDecisionOutcome.EXECUTION_FAILURE
        ),
        selected_candidate_id=None,
        ranked_candidates=summary.ranked_candidates,
        excluded_candidates=summary.excluded_candidates,
        rationale=reason,
        constraint_satisfaction_summary=(
            "Competitive debate protocol did not proceed past proposal barrier."
        ),
        key_trade_offs=[],
        rejected_alternatives=[],
        evidence_ids=[],
        debate_influenced_outcome=False,
        debate_influence_summary="Debate did not run due to insufficient substantive proposals.",
        criteria_version=config.judge.criteria_version,
        weights=config.judge.weights.as_dict(),
        normalized_weights=config.judge.weights.normalized(),
        anchors=config.judge.anchors,
        score_tolerance=config.judge.score_tolerance,
        tie_break_policy=config.judge.tie_break_policy,
        environment_revision=env_rev,
        fallback_used=False,
        degraded_ai_judgment=True,
        fallback_reason=reason,
        selection_policy_used="insufficient_proposals_aborted",
        validation_errors=[],
        repair_attempted=False,
    )

    if len(state.get("initial_proposals", {})) == 0:
        await emitter.emit(
            event_type=DebateEventType.EXECUTION_FAILED.value,
            round_num=0,
            phase=OrchestrationPhase.BARRIER,
            logical_key="insufficient_zero_proposals",
            payload={"reason": reason, "stopReason": StopReason.INSUFFICIENT_PROPOSALS.value},
        )

    await emitter.emit(
        event_type=DebateEventType.JUDGE_VERDICT.value,
        round_num=state["round"],
        phase=OrchestrationPhase.EVALUATION,
        logical_key="judge_verdict",
        payload=verdict.model_dump(mode="json", by_alias=True),
    )

    patch: dict[str, Any] = {
        "phase": OrchestrationPhase.EVALUATION.value,
        "verdict": verdict.model_dump(mode="json"),
    }
    patch.update(emitter_state_patch(emitter))
    return patch
