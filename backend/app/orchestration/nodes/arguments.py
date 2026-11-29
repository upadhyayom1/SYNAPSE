"""Round initialization and parallel public argument phase nodes."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Send

from app.evaluation.ranking import evaluate_candidates
from app.orchestration.budgets import (
    compute_phase_model_allowance,
    make_operation_id,
    reconcile_operation_usage,
    reserve_phase_allocations,
)
from app.orchestration.nodes.common import (
    build_agent_phase_request,
    build_emitter,
    build_public_snapshot,
    check_boundary_control,
    emitter_state_patch,
    execute_worker_phase,
    scope_tool_records,
)
from app.orchestration.state import (
    DebateGraphState,
    GraphRuntimeContext,
    parse_config,
    parse_ledger,
)
from app.orchestration.validation import validate_argument_message
from app.schemas.agent import SafeAgentError
from app.schemas.common import DebatePhase, ExecutionStatus, new_id, utc_now
from app.schemas.debate import AgentPhaseResult
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResultAdapter
from app.schemas.orchestration import (
    AgentFailureRecord,
    DebateRound,
    OrchestrationPhase,
    StopReason,
)


async def round_start_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Advance round counter exactly once, snapshot pre-round score, and emit round.started."""
    config = parse_config(state)
    new_round = state["round"] + 1
    now = utc_now()

    candidates = {
        k: PathResultAdapter.model_validate(v) for k, v in state.get("candidates", {}).items()
    }
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    eval_summary = evaluate_candidates(
        candidates,
        evidence_store,
        config.judge,
        expected_revision=config.environment_summary.environment_revision,
        environment_summary=config.environment_summary,
    )
    current_best = (
        eval_summary.ranked_candidates[0].total_score if eval_summary.ranked_candidates else None
    )

    updated_state = dict(state)
    updated_state["round"] = new_round
    abort, ctrl_patch = await check_boundary_control(
        updated_state,  # type: ignore[arg-type]
        runtime,
        phase=OrchestrationPhase.ARGUMENT,
    )
    if abort:
        ctrl_patch["round"] = new_round
        return ctrl_patch

    emitter = build_emitter(updated_state, runtime)  # type: ignore[arg-type]
    await emitter.emit(
        event_type=DebateEventType.ROUND_STARTED.value,
        round_num=new_round,
        phase=OrchestrationPhase.ARGUMENT,
        logical_key=f"round_start_{new_round}",
        payload={"round": new_round, "maxRounds": config.budgets.max_rounds},
    )

    round_rec = DebateRound(round_number=new_round, started_at=now)
    patch: dict[str, Any] = {
        "round": new_round,
        "phase": OrchestrationPhase.ARGUMENT.value,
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
        phase=OrchestrationPhase.ARGUMENT,
    )
    if abort:
        return ctrl_patch

    config = parse_config(state)
    ledger = parse_ledger(state)
    deadline_dt = datetime.fromisoformat(state["deadline_at"])
    active_ids = set(state.get("initial_proposals", {}).keys())
    active_agents = [a for a in config.agents if a.agent_id in active_ids] or list(config.agents)

    want_model = compute_phase_model_allowance(
        ledger,
        config.budgets,
        agent_count=len(active_agents),
        desired_max=4,
        reserve_judge_calls=True,
    )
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
            want_model,
            max(1, min(3, config.budgets.max_agent_tool_calls)),
            0,
        )
        for agent in active_agents
    ]

    updated_ledger, allocations, rejected = reserve_phase_allocations(
        ledger,
        config.budgets,
        requests_spec,
        deadline_utc=deadline_dt,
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
            "phase": OrchestrationPhase.ARGUMENT.value,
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
    proposals_by_agent, candidates_by_id, evidence_catalog, _ = build_public_snapshot(state)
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

        req = build_agent_phase_request(
            config=config,
            agent=agent,
            phase=DebatePhase.ARGUMENT,
            round_number=state["round"],
            operation_id=op_id,
            budget=alloc_raw,
            proposals_by_agent=proposals_by_agent,
            candidates_by_id=candidates_by_id,
            evidence_catalog=evidence_catalog,
        )
        timeout_s = min(config.budgets.per_call_timeout_s, agent.model_profile.timeout_s)
        sends.append(
            Send(
                "argument_worker",
                {"request": req.model_dump(mode="json"), "call_timeout_s": timeout_s},
            )
        )

    if not sends:
        return "evaluation"
    return sends


async def argument_worker_node(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Execute one agent argument phase safely."""
    return await execute_worker_phase(arg, runtime)


async def argument_barrier_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Validate public arguments, claims, and tool records deterministically in agent order."""
    config = parse_config(state)
    ledger = parse_ledger(state)
    emitter = build_emitter(state, runtime)
    expected_rev = config.environment_summary.environment_revision
    current_round = state["round"]
    known_agents = {a.agent_id for a in config.agents}

    candidates = {
        k: PathResultAdapter.model_validate(v) for k, v in state.get("candidates", {}).items()
    }
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    staged = state.get("staged_phase_results", {})

    existing_msg_ids = {
        str(m.get("argument", m)["message_id"]) for m in state.get("messages", [])
    }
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
        failed_tools = sum(1 for tr in res.trace.tool_calls if tr.status in ("rejected", "error"))
        failed_models = (
            1
            if res.status in (ExecutionStatus.PROVIDER_ERROR, ExecutionStatus.INVALID_OUTPUT)
            and res.usage.model_calls > 0
            else 0
        )
        ledger = reconcile_operation_usage(
            ledger,
            operation_id=res.operation_id,
            agent_id=agent.agent_id,
            usage=res.usage,
            failed_model_calls=failed_models,
            failed_tool_calls=failed_tools,
        )

        for tr in scope_tool_records(res.trace.tool_calls, operation_id=res.operation_id):
            new_tools.append(tr.model_dump(mode="json"))

        if res.status != ExecutionStatus.SUCCESS or res.error is not None:
            err = res.error or SafeAgentError(
                code=f"ARGUMENT_{res.status.value.upper()}",
                message=f"Agent argument ended with '{res.status.value}'.",
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=op_id,
                agent_id=agent.agent_id,
                phase=OrchestrationPhase.ARGUMENT,
                round_number=current_round,
                code=err.code,
                message=err.message,
                outcome=res.status,
            )
            new_failures.append(fail.model_dump(mode="json"))
            await emitter.emit(
                event_type=DebateEventType.AGENT_FAILED.value,
                round_num=current_round,
                phase=OrchestrationPhase.ARGUMENT,
                logical_key=f"fail_{op_id}",
                agent_id=agent.agent_id,
                payload={"code": err.code, "message": err.message},
            )
            continue

        if res.argument is not None:
            msg = res.argument
            if msg.message_id in existing_msg_ids or msg.message_id in seen_batch_msg_ids:
                new_failures.append(
                    AgentFailureRecord(
                        failure_id=new_id("fail"),
                        operation_id=op_id,
                        agent_id=agent.agent_id,
                        phase=OrchestrationPhase.ARGUMENT,
                        round_number=current_round,
                        code="CONFLICTING_MESSAGE_ID",
                        message=f"Rejected duplicate/conflicting message_id '{msg.message_id}'.",
                        outcome=ExecutionStatus.INVALID_OUTPUT,
                    ).model_dump(mode="json")
                )
            else:
                seen_batch_msg_ids.add(msg.message_id)
                seq += 1
                validated_rec = validate_argument_message(
                    msg,
                    expected_phase=DebatePhase.ARGUMENT,
                    expected_round=current_round,
                    expected_speaker_id=agent.agent_id,
                    expected_revision=expected_rev,
                    known_agent_ids=known_agents,
                    candidates=candidates,
                    evidence_store=evidence_store,
                    sequence=seq,
                )
                new_messages.append(validated_rec.model_dump(mode="json"))
                if validated_rec.status != "rejected":
                    await emitter.emit(
                        event_type=DebateEventType.ARGUMENT_COMPLETED.value,
                        round_num=current_round,
                        phase=OrchestrationPhase.ARGUMENT,
                        logical_key=f"arg_{validated_rec.argument.message_id}",
                        agent_id=agent.agent_id,
                        payload=validated_rec.model_dump(mode="json", by_alias=True),
                    )

        if res.round_request is not None:
            rr = res.round_request
            if (
                rr.agent_id == agent.agent_id
                and rr.round_number == current_round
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
