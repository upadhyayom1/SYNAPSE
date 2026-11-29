"""Targeted challenge dispatch, validation, duplicate detection, and issue registry update."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Send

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
from app.orchestration.validation import (
    validate_argument_message,
    validate_challenge_record,
)
from app.schemas.agent import SafeAgentError
from app.schemas.common import DebatePhase, ExecutionStatus, new_id
from app.schemas.debate import AgentPhaseResult, ArgumentType, RequestedAction
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResultAdapter
from app.schemas.orchestration import (
    AgentFailureRecord,
    ChallengeRecord,
    OrchestrationPhase,
    RecordedArgument,
    StopReason,
)


async def challenge_dispatch_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Reserve budgets and check controls before cross-agent challenge fan-out."""
    if state.get("stop_reason") is not None:
        return {}

    abort, ctrl_patch = await check_boundary_control(
        state,
        runtime,
        phase=OrchestrationPhase.CHALLENGE,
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
        desired_max=3,
        reserve_judge_calls=True,
    )
    requests_spec = [
        (
            make_operation_id(
                config.session_id,
                config.attempt,
                DebatePhase.CHALLENGE,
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
                "degraded_reasons": rejected or ["Budget exhausted before challenge phase."],
                "budget_ledger": updated_ledger.model_dump(mode="json"),
            }
        )
        return ctrl_patch

    ctrl_patch.update(
        {
            "phase": OrchestrationPhase.CHALLENGE.value,
            "budget_ledger": updated_ledger.model_dump(mode="json"),
            "pending_refinement_targets": {
                op_id: alloc.model_dump(mode="json") for op_id, alloc in allocations.items()
            },
        }
    )
    return ctrl_patch


def fan_out_challenges(state: DebateGraphState) -> list[Send] | str:
    """Fan out parallel challenge evaluation tasks across active agents."""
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
            DebatePhase.CHALLENGE,
            state["round"],
            agent.agent_id,
        )
        alloc_raw = allocations.get(op_id)
        if alloc_raw is None:
            continue

        req = build_agent_phase_request(
            config=config,
            agent=agent,
            phase=DebatePhase.CHALLENGE,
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
                "challenge_worker",
                {"request": req.model_dump(mode="json"), "call_timeout_s": timeout_s},
            )
        )

    if not sends:
        return "evaluation"
    return sends


async def challenge_worker_node(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Execute one agent challenge call safely."""
    return await execute_worker_phase(arg, runtime)


async def challenge_barrier_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Validate targeted challenges, prevent duplicates, and route assignments to target agents."""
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
    existing_messages: dict[str, RecordedArgument] = {}
    for raw_msg in state.get("messages", []):
        rec = RecordedArgument.model_validate(raw_msg)
        existing_messages[rec.argument.message_id] = rec

    existing_challenges = {
        k: ChallengeRecord.model_validate(v) for k, v in state.get("challenges", {}).items()
    }
    staged = state.get("staged_phase_results", {})

    new_challenges: dict[str, dict[str, Any]] = {}
    new_messages: list[dict[str, Any]] = []
    new_failures: list[dict[str, Any]] = []
    new_tools: list[dict[str, Any]] = []
    seq = len(state.get("messages", []))

    for agent in config.agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.CHALLENGE,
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
                code=f"CHALLENGE_{res.status.value.upper()}",
                message=f"Agent challenge ended with '{res.status.value}'.",
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=op_id,
                agent_id=agent.agent_id,
                phase=OrchestrationPhase.CHALLENGE,
                round_number=current_round,
                code=err.code,
                message=err.message,
                outcome=res.status,
            )
            new_failures.append(fail.model_dump(mode="json"))
            await emitter.emit(
                event_type=DebateEventType.AGENT_FAILED.value,
                round_num=current_round,
                phase=OrchestrationPhase.CHALLENGE,
                logical_key=f"fail_{op_id}",
                agent_id=agent.agent_id,
                payload={"code": err.code, "message": err.message},
            )
            continue

        msg = res.argument
        if msg is None:
            continue

        target_agent_id = msg.target_agent_id
        if target_agent_id is None and msg.target_candidate_id in candidates:
            target_agent_id = candidates[msg.target_candidate_id].agent_id

        if msg.argument_type == ArgumentType.CHALLENGE and target_agent_id is not None:
            candidate_ch = ChallengeRecord(
                challenge_id=f"ch_{msg.message_id}",
                round_number=current_round,
                challenger_agent_id=agent.agent_id,
                challenger_name=agent.name,
                target_agent_id=target_agent_id,
                target_candidate_id=msg.target_candidate_id,
                target_message_id=msg.response_to_message_id,
                source_message_id=msg.message_id,
                evidence_ids=list(msg.evidence_ids),
                claims=list(msg.claims),
                explanation=msg.summary,
                requested_action=(
                    msg.requested_action
                    if msg.requested_action != RequestedAction.NONE
                    else RequestedAction.REQUEST_REBUTTAL
                ),
                environment_revision=expected_rev,
            )
            checked, accepted, _reason = validate_challenge_record(
                candidate_ch,
                expected_round=current_round,
                expected_challenger_id=agent.agent_id,
                expected_revision=expected_rev,
                known_agent_ids=known_agents,
                candidates=candidates,
                evidence_store=evidence_store,
                existing_messages=existing_messages,
                existing_challenges=existing_challenges,
            )
            existing_challenges[checked.challenge_id] = checked
            new_challenges[checked.challenge_id] = checked.model_dump(mode="json")

            if accepted:
                await emitter.emit(
                    event_type=DebateEventType.CHALLENGE_CREATED.value,
                    round_num=current_round,
                    phase=OrchestrationPhase.CHALLENGE,
                    logical_key=f"ch_{checked.challenge_id}",
                    agent_id=agent.agent_id,
                    payload=checked.model_dump(mode="json", by_alias=True),
                )
        else:
            seq += 1
            validated_rec = validate_argument_message(
                msg,
                expected_phase=DebatePhase.CHALLENGE,
                expected_round=current_round,
                expected_speaker_id=agent.agent_id,
                expected_revision=expected_rev,
                known_agent_ids=known_agents,
                candidates=candidates,
                evidence_store=evidence_store,
                sequence=seq,
            )
            new_messages.append(validated_rec.model_dump(mode="json"))

    # Route ALL currently open challenges strictly to their target_agent_id owner
    assignments: dict[str, list[dict[str, Any]]] = {}
    for ch in existing_challenges.values():
        if ch.status == "open" and ch.target_agent_id in known_agents:
            assignments.setdefault(ch.target_agent_id, []).append(ch.model_dump(mode="json"))

    comparative_mode = len(assignments) == 0

    patch: dict[str, Any] = {
        "staged_phase_results": {"__clear__": True},
        "pending_refinement_targets": {},
        "budget_ledger": ledger.model_dump(mode="json"),
        "challenges": new_challenges,
        "messages": new_messages,
        "failures": new_failures,
        "tool_records": new_tools,
        "pending_rebuttal_assignments": assignments,
        "comparative_critique_mode": comparative_mode,
    }
    patch.update(emitter_state_patch(emitter))
    return patch
