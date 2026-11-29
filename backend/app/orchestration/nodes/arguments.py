"""Round initialization and parallel public argument phase nodes."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Send

from app.evaluation.ranking import evaluate_candidates
from app.orchestration.budgets import (
    make_operation_id,
    reconcile_operation_usage,
    reserve_phase_allocations,
)
from app.orchestration.nodes.common import (
    build_emitter,
    build_public_snapshot,
    check_boundary_control,
    emitter_state_patch,
    invoke_agent_safely,
    worker_staging_patch,
)
from app.orchestration.state import (
    DebateGraphState,
    GraphRuntimeContext,
    parse_config,
    parse_ledger,
)
from app.orchestration.validation import validate_argument_message
from app.schemas.agent import (
    AgentErrorInfo,
    AgentPhaseRequest,
    AgentPhaseResult,
    DebatePhase,
    PhaseOutcome,
)
from app.schemas.common import new_id, utc_now
from app.schemas.debate import AgentFailureRecord, DebateRound, StopReason
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResult

ARGUMENT_ALLOWED_TOOLS = [
    "get_environment",
    "get_constraints",
    "compare_paths",
    "get_agent_proposal",
    "request_rebuttal",
]


async def round_start_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Advance round counter exactly once, snapshot pre-round score, and emit round.started."""
    config = parse_config(state)
    new_round = state["round"] + 1
    now = utc_now()

    # Record best eligible score prior to this round for material improvement tracking
    candidates = {k: PathResult.model_validate(v) for k, v in state.get("candidates", {}).items()}
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    eval_summary = evaluate_candidates(
        candidates,
        evidence_store,
        config.judge,
        expected_revision=config.environment.revision,
    )
    current_best = (
        eval_summary.ranked_candidates[0].total_score if eval_summary.ranked_candidates else None
    )

    updated_state = dict(state)
    updated_state["round"] = new_round
    abort, ctrl_patch = await check_boundary_control(
        updated_state,  # type: ignore[arg-type]
        runtime,
        phase=DebatePhase.ARGUMENT,
    )
    if abort:
        ctrl_patch["round"] = new_round
        return ctrl_patch

    emitter = build_emitter(updated_state, runtime)  # type: ignore[arg-type]
    await emitter.emit(
        event_type=DebateEventType.ROUND_STARTED.value,
        round_num=new_round,
        phase=DebatePhase.ARGUMENT,
        logical_key=f"round_start_{new_round}",
        payload={"round": new_round, "maxRounds": config.budgets.max_rounds},
    )

    round_rec = DebateRound(round=new_round, started_at=now)
    patch: dict[str, Any] = {
        "round": new_round,
        "phase": DebatePhase.ARGUMENT.value,
        "active_round_started_at": now.isoformat(),
        "prev_best_score": state.get("last_best_score"),
        "last_best_score": current_best,
        "rounds": [round_rec.model_dump(mode="json")],
    }
    for k, v in ctrl_patch.items():
        if k not in ("round", "phase"):
            patch[k] = v
    patch.update(emitter_state_patch(emitter))
    return patch


async def argument_dispatch_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Check controls and reserve budgets for parallel argument generation."""
    if state.get("stop_reason") is not None:
        return {}

    abort, ctrl_patch = await check_boundary_control(
        state,
        runtime,
        phase=DebatePhase.ARGUMENT,
    )
    if abort:
        return ctrl_patch

    config = parse_config(state)
    ledger = parse_ledger(state)
    active_ids = set(state.get("initial_proposals", {}).keys())
    active_agents = [a for a in config.agents if a.agent_id in active_ids] or list(config.agents)

    requests_spec = [
        (
            make_operation_id(
                config.session_id,
                config.attempt,
                DebatePhase.ARGUMENT,
                state["round"],
                agent.agent_id,
            ),
            agent.agent_id,
            1,
            min(2, config.budgets.max_agent_tool_calls),
            0,
        )
        for agent in active_agents
    ]

    updated_ledger, allocations, rejected = reserve_phase_allocations(
        ledger,
        config.budgets,
        requests_spec,
        timeout_s=config.budgets.per_call_timeout_s,
        reserve_judge_calls=True,
    )

    if not allocations:
        degraded = state["round"] == 1 and not state.get("rebuttal_satisfied", False)
        ctrl_patch.update(
            {
                "stop_reason": StopReason.BUDGET_EXHAUSTED.value,
                "is_degraded": state.get("is_degraded", False) or degraded,
                "degraded_reasons": rejected or ["Budget exhausted before argument phase."],
                "budget_ledger": updated_ledger.model_dump(mode="json"),
            }
        )
        return ctrl_patch

    ctrl_patch.update(
        {
            "phase": DebatePhase.ARGUMENT.value,
            "budget_ledger": updated_ledger.model_dump(mode="json"),
            "pending_refinement_targets": {
                op_id: alloc.model_dump(mode="json") for op_id, alloc in allocations.items()
            },
        }
    )
    return ctrl_patch


def fan_out_arguments(state: DebateGraphState) -> list[Send] | str:
    """Fan out parallel argument requests with immutable public snapshot."""
    stop_reason = state.get("stop_reason")
    if stop_reason == StopReason.CANCELLED.value:
        return "finalize"
    if stop_reason is not None:
        if state["round"] == 1 and not state.get("rebuttal_satisfied", False):
            return "finalize"
        return "evaluation"

    config = parse_config(state)
    allocations = state.get("pending_refinement_targets", {})
    deadline_dt = datetime.fromisoformat(state["deadline_at"])
    proposals, candidates, evidence, messages, challenges = build_public_snapshot(state)
    active_ids = set(state.get("initial_proposals", {}).keys())
    active_agents = [a for a in config.agents if a.agent_id in active_ids] or list(config.agents)

    sends: list[Send] = []
    for agent in active_agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.ARGUMENT,
            state["round"],
            agent.agent_id,
        )
        alloc_raw = allocations.get(op_id)
        if alloc_raw is None:
            continue

        req = AgentPhaseRequest(
            session_id=config.session_id,
            attempt=config.attempt,
            round=state["round"],
            phase=DebatePhase.ARGUMENT,
            operation_id=op_id,
            environment=config.environment,
            robot=config.robot,
            mission=config.mission,
            agent=agent,
            visible_proposals=proposals,
            visible_candidates=candidates,
            visible_evidence=evidence,
            visible_messages=messages,
            visible_challenges=challenges,
            incoming_challenges=[],
            identical_path_groups=list(state.get("identical_path_groups", [])),
            allowed_tools=list(ARGUMENT_ALLOWED_TOOLS),
            budget=alloc_raw,
            deadline_at=deadline_dt,
        )
        sends.append(Send("argument_worker", {"request": req.model_dump(mode="json")}))

    if not sends:
        return "evaluation"
    return sends


async def argument_worker_node(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Execute one agent argument phase safely."""
    req = AgentPhaseRequest.model_validate(arg["request"])
    result, newly_emitted, pub_failures, ev_degraded = await invoke_agent_safely(req, runtime)
    return worker_staging_patch(
        req.operation_id,
        result,
        newly_emitted,
        pub_failures,
        ev_degraded,
    )


async def argument_barrier_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Validate public arguments, claims, and tool records deterministically in agent order."""
    config = parse_config(state)
    ledger = parse_ledger(state)
    emitter = build_emitter(state, runtime)
    expected_rev = config.environment.revision
    current_round = state["round"]
    known_agents = {a.agent_id for a in config.agents}

    candidates = {k: PathResult.model_validate(v) for k, v in state.get("candidates", {}).items()}
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    staged = state.get("staged_phase_results", {})

    existing_msg_ids = {m["message_id"] for m in state.get("messages", [])}
    seen_batch_msg_ids: set[str] = set()
    seen_round_req_ids = {r["request_id"] for r in state.get("round_requests", [])}
    new_messages: list[dict[str, Any]] = []
    new_round_reqs: list[dict[str, Any]] = []
    new_failures: list[dict[str, Any]] = []
    new_tools: list[dict[str, Any]] = []
    seq = len(state.get("messages", []))

    for agent in config.agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.ARGUMENT,
            current_round,
            agent.agent_id,
        )
        raw_res = staged.get(op_id)
        if raw_res is None:
            continue

        res = AgentPhaseResult.model_validate(raw_res)
        ledger = reconcile_operation_usage(
            ledger,
            operation_id=res.operation_id,
            agent_id=agent.agent_id,
            usage=res.usage,
        )

        for tr in res.tool_records:
            new_tools.append(tr.model_dump(mode="json"))

        if res.outcome != PhaseOutcome.SUCCESS or res.error is not None:
            err = res.error or AgentErrorInfo(
                code=f"ARGUMENT_{res.outcome.value.upper()}",
                message=f"Agent argument ended with '{res.outcome.value}'.",
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=op_id,
                agent_id=agent.agent_id,
                phase=DebatePhase.ARGUMENT,
                round=current_round,
                code=err.code,
                message=err.message,
                outcome=res.outcome,
            )
            new_failures.append(fail.model_dump(mode="json"))
            await emitter.emit(
                event_type=DebateEventType.AGENT_FAILED.value,
                round_num=current_round,
                phase=DebatePhase.ARGUMENT,
                logical_key=f"fail_{op_id}",
                agent_id=agent.agent_id,
                payload={"code": err.code, "message": err.message},
            )
            continue

        for msg in res.messages:
            if msg.message_id in existing_msg_ids or msg.message_id in seen_batch_msg_ids:
                new_failures.append(
                    AgentFailureRecord(
                        failure_id=new_id("fail"),
                        operation_id=op_id,
                        agent_id=agent.agent_id,
                        phase=DebatePhase.ARGUMENT,
                        round=current_round,
                        code="CONFLICTING_MESSAGE_ID",
                        message=f"Rejected duplicate/conflicting message_id '{msg.message_id}'.",
                        outcome=PhaseOutcome.INVALID_OUTPUT,
                    ).model_dump(mode="json")
                )
                continue
            seen_batch_msg_ids.add(msg.message_id)
            seq += 1
            validated = validate_argument_message(
                msg.model_copy(update={"sequence": seq}),
                expected_phase=DebatePhase.ARGUMENT,
                expected_round=current_round,
                expected_speaker_id=agent.agent_id,
                expected_revision=expected_rev,
                known_agent_ids=known_agents,
                candidates=candidates,
                evidence_store=evidence_store,
            )
            new_messages.append(validated.model_dump(mode="json"))
            if validated.status != "rejected":
                await emitter.emit(
                    event_type=DebateEventType.ARGUMENT_COMPLETED.value,
                    round_num=current_round,
                    phase=DebatePhase.ARGUMENT,
                    logical_key=f"arg_{validated.message_id}",
                    agent_id=agent.agent_id,
                    payload=validated.model_dump(mode="json", by_alias=True),
                )

        for rr in res.round_requests:
            if (
                rr.agent_id == agent.agent_id
                and rr.round == current_round
                and rr.request_id not in seen_round_req_ids
            ):
                seen_round_req_ids.add(rr.request_id)
                new_round_reqs.append(rr.model_dump(mode="json"))

    patch: dict[str, Any] = {
        "staged_phase_results": {"__clear__": True},
        "pending_refinement_targets": {},
        "budget_ledger": ledger.model_dump(mode="json"),
        "messages": new_messages,
        "round_requests": new_round_reqs,
        "failures": new_failures,
        "tool_records": new_tools,
    }
    patch.update(emitter_state_patch(emitter))
    return patch
