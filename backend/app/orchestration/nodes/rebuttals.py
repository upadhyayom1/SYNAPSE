"""Targeted rebuttal routing, mandatory substantive rebuttal verification, and concessions."""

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
    is_substantive_rebuttal_message,
    validate_argument_message,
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
    RefinementRequest,
    StopReason,
)


async def rebuttal_dispatch_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Route targeted challenges to owner agents (or comparative critique if none exist)."""
    if state.get("stop_reason") is not None:
        return {}

    abort, ctrl_patch = await check_boundary_control(
        state,
        runtime,
        phase=OrchestrationPhase.REBUTTAL,
    )
    if abort:
        return ctrl_patch

    config = parse_config(state)
    ledger = parse_ledger(state)
    deadline_dt = datetime.fromisoformat(state["deadline_at"])
    assignments = state.get("pending_rebuttal_assignments", {})
    comparative_mode = bool(state.get("comparative_critique_mode", False))

    active_ids = set(state.get("initial_proposals", {}).keys())
    if assignments:
        target_agents = [a for a in config.agents if a.agent_id in assignments]
    elif comparative_mode:
        target_agents = [a for a in config.agents if a.agent_id in active_ids] or list(
            config.agents
        )
    else:
        target_agents = []

    if not target_agents:
        ctrl_patch["pending_refinement_targets"] = {}
        return ctrl_patch

    want_model = compute_phase_model_allowance(
        ledger,
        config.budgets,
        agent_count=len(target_agents),
        desired_max=4,
        reserve_judge_calls=True,
    )
    requests_spec = [
        (
            make_operation_id(
                config.session_id,
                config.attempt,
                DebatePhase.REBUTTAL,
                state["round"],
                agent.agent_id,
            ),
            agent.agent_id,
            want_model,
            max(1, min(3, config.budgets.max_agent_tool_calls)),
            0,
        )
        for agent in target_agents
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
                "degraded_reasons": rejected or ["Budget exhausted before rebuttal phase."],
                "budget_ledger": updated_ledger.model_dump(mode="json"),
            }
        )
        return ctrl_patch

    ctrl_patch.update(
        {
            "phase": OrchestrationPhase.REBUTTAL.value,
            "budget_ledger": updated_ledger.model_dump(mode="json"),
            "pending_refinement_targets": {
                op_id: alloc.model_dump(mode="json") for op_id, alloc in allocations.items()
            },
        }
    )
    return ctrl_patch


def fan_out_rebuttals(state: DebateGraphState) -> list[Send] | str:
    """Fan out targeted rebuttal requests exclusively to assigned challenge owners."""
    stop_reason = state.get("stop_reason")
    if stop_reason == StopReason.CANCELLED.value:
        return "finalize"
    if stop_reason is not None:
        if state["round"] == 1 and not state.get("rebuttal_satisfied", False):
            return "finalize"
        return "evaluation"

    config = parse_config(state)
    allocations = state.get("pending_refinement_targets", {})
    assignments = state.get("pending_rebuttal_assignments", {})
    proposals_by_agent, candidates_by_id, evidence_catalog, _ = build_public_snapshot(state)

    sends: list[Send] = []
    for agent in config.agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.REBUTTAL,
            state["round"],
            agent.agent_id,
        )
        alloc_raw = allocations.get(op_id)
        if alloc_raw is None:
            continue

        incoming = [
            ChallengeRecord.model_validate(ch) for ch in assignments.get(agent.agent_id, [])
        ]

        req = build_agent_phase_request(
            config=config,
            agent=agent,
            phase=DebatePhase.REBUTTAL,
            round_number=state["round"],
            operation_id=op_id,
            budget=alloc_raw,
            proposals_by_agent=proposals_by_agent,
            candidates_by_id=candidates_by_id,
            evidence_catalog=evidence_catalog,
            incoming_challenges=incoming,
        )
        timeout_s = min(config.budgets.per_call_timeout_s, agent.model_profile.timeout_s)
        sends.append(
            Send(
                "rebuttal_worker",
                {"request": req.model_dump(mode="json"), "call_timeout_s": timeout_s},
            )
        )

    if not sends:
        return "rebuttal_barrier"
    return sends


async def rebuttal_worker_node(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Execute one targeted agent rebuttal call safely."""
    return await execute_worker_phase(arg, runtime)


def _agent_default_candidate_id(
    agent_id: str,
    state: DebateGraphState,
    candidates: dict[str, PathResultAdapter],
) -> str | None:
    prop_raw = state.get("initial_proposals", {}).get(agent_id)
    if prop_raw and prop_raw.get("candidate_id") in candidates:
        return str(prop_raw["candidate_id"])
    owned = sorted(
        (c for c in candidates.values() if c.agent_id == agent_id),
        key=lambda c: (c.revision, c.candidate_id),
    )
    return owned[-1].candidate_id if owned else None


async def rebuttal_barrier_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Validate rebuttals, update challenge registry, and enforce mandatory Round 1 rebuttal."""
    config = parse_config(state)
    ledger = parse_ledger(state)
    emitter = build_emitter(state, runtime)
    expected_rev = config.environment_summary.environment_revision
    current_round = state["round"]
    known_agents = {a.agent_id for a in config.agents}
    comparative_mode = bool(state.get("comparative_critique_mode", False))

    candidates = {
        k: PathResultAdapter.model_validate(v) for k, v in state.get("candidates", {}).items()
    }
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    all_challenges = {
        k: ChallengeRecord.model_validate(v) for k, v in state.get("challenges", {}).items()
    }
    assignments = state.get("pending_rebuttal_assignments", {})
    staged = state.get("staged_phase_results", {})

    existing_msg_ids = {
        str(m.get("argument", m)["message_id"]) for m in state.get("messages", [])
    }
    seen_batch_msg_ids: set[str] = set()
    seen_round_req_ids = {r["request_id"] for r in state.get("round_requests", [])}
    seen_ref_req_ids = {r["request_id"] for r in state.get("refinement_requests", [])}
    new_messages: list[dict[str, Any]] = []
    updated_challenges: dict[str, dict[str, Any]] = {}
    new_refinement_reqs: list[dict[str, Any]] = []
    new_round_reqs: list[dict[str, Any]] = []
    new_failures: list[dict[str, Any]] = []
    new_tools: list[dict[str, Any]] = []
    seq = len(state.get("messages", []))
    substantive_rebuttals_this_round = 0

    for agent in config.agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.REBUTTAL,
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
                code=f"REBUTTAL_{res.status.value.upper()}",
                message=f"Agent rebuttal ended with '{res.status.value}'.",
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=op_id,
                agent_id=agent.agent_id,
                phase=OrchestrationPhase.REBUTTAL,
                round_number=current_round,
                code=err.code,
                message=err.message,
                outcome=res.status,
            )
            new_failures.append(fail.model_dump(mode="json"))
            await emitter.emit(
                event_type=DebateEventType.AGENT_FAILED.value,
                round_num=current_round,
                phase=OrchestrationPhase.REBUTTAL,
                logical_key=f"fail_{op_id}",
                agent_id=agent.agent_id,
                payload={"code": err.code, "message": err.message},
            )
            continue

        incoming_for_agent = {
            ch["challenge_id"]: ChallengeRecord.model_validate(ch)
            for ch in assignments.get(agent.agent_id, [])
        }

        if res.argument is not None:
            msg = res.argument
            if msg.message_id in existing_msg_ids or msg.message_id in seen_batch_msg_ids:
                new_failures.append(
                    AgentFailureRecord(
                        failure_id=new_id("fail"),
                        operation_id=op_id,
                        agent_id=agent.agent_id,
                        phase=OrchestrationPhase.REBUTTAL,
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
                    expected_phase=DebatePhase.REBUTTAL,
                    expected_round=current_round,
                    expected_speaker_id=agent.agent_id,
                    expected_revision=expected_rev,
                    known_agent_ids=known_agents,
                    candidates=candidates,
                    evidence_store=evidence_store,
                    challenges=all_challenges,
                    sequence=seq,
                )
                new_messages.append(validated_rec.model_dump(mode="json"))
                arg = validated_rec.argument

                is_substantive = is_substantive_rebuttal_message(
                    validated_rec,
                    incoming_challenges=incoming_for_agent,
                    comparative_critique_mode=comparative_mode,
                )

                if is_substantive:
                    substantive_rebuttals_this_round += 1
                    await emitter.emit(
                        event_type=DebateEventType.REBUTTAL_COMPLETED.value,
                        round_num=current_round,
                        phase=OrchestrationPhase.REBUTTAL,
                        logical_key=f"reb_{arg.message_id}",
                        agent_id=agent.agent_id,
                        payload=validated_rec.model_dump(mode="json", by_alias=True),
                    )

                    wants_refinement = (
                        arg.requested_action == RequestedAction.REQUEST_REFINEMENT
                        or arg.argument_type == ArgumentType.REFINEMENT_NOTE
                    )

                    if arg.response_to_message_id and arg.response_to_message_id in all_challenges:
                        ch = all_challenges[arg.response_to_message_id]
                        if (
                            arg.argument_type == ArgumentType.CONCESSION
                            or arg.requested_action == RequestedAction.CONCEDE
                        ):
                            ch_updated = ch.model_copy(
                                update={
                                    "status": "conceded",
                                    "response_message_id": arg.message_id,
                                    "resolution_note": (
                                        "Target agent issued an evidence-backed concession."
                                    ),
                                }
                            )
                        elif wants_refinement:
                            ch_updated = ch.model_copy(
                                update={
                                    "status": "addressed",
                                    "response_message_id": arg.message_id,
                                    "resolution_note": (
                                        "Target agent requested candidate refinement."
                                    ),
                                }
                            )
                        else:
                            ch_updated = ch.model_copy(
                                update={
                                    "status": "resolved",
                                    "response_message_id": arg.message_id,
                                    "resolution_note": "Addressed with verified rebuttal evidence.",
                                }
                            )
                        all_challenges[ch.challenge_id] = ch_updated
                        updated_challenges[ch.challenge_id] = ch_updated.model_dump(mode="json")

                    if wants_refinement:
                        parent_cid = _agent_default_candidate_id(agent.agent_id, state, candidates)
                        if parent_cid is not None:
                            ref_id = f"ref_{arg.message_id}"
                            if ref_id not in seen_ref_req_ids:
                                seen_ref_req_ids.add(ref_id)
                                ch_refs = (
                                    [arg.response_to_message_id]
                                    if arg.response_to_message_id
                                    and arg.response_to_message_id in all_challenges
                                    else []
                                )
                                new_refinement_reqs.append(
                                    RefinementRequest(
                                        request_id=ref_id,
                                        agent_id=agent.agent_id,
                                        round_number=current_round,
                                        parent_candidate_id=parent_cid,
                                        challenge_ids=ch_refs,
                                        reason=arg.summary,
                                    ).model_dump(mode="json")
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

    rebuttal_ok_now = bool(state.get("rebuttal_satisfied", False)) or (
        substantive_rebuttals_this_round > 0
    )

    patch: dict[str, Any] = {
        "staged_phase_results": {"__clear__": True},
        "pending_refinement_targets": {},
        "pending_rebuttal_assignments": {},
        "comparative_critique_mode": False,
        "budget_ledger": ledger.model_dump(mode="json"),
        "messages": new_messages,
        "challenges": updated_challenges,
        "refinement_requests": new_refinement_reqs,
        "round_requests": new_round_reqs,
        "failures": new_failures,
        "tool_records": new_tools,
        "rebuttal_satisfied": rebuttal_ok_now,
    }

    if current_round == 1 and config.budgets.require_rebuttal_round and not rebuttal_ok_now:
        patch["is_degraded"] = True
        patch["stop_reason"] = StopReason.REBUTTAL_FAILED.value
        patch["degraded_reasons"] = [
            "Mandatory Round 1 rebuttal failed: no substantive challenge response or "
            "evidence-backed comparative critique occurred."
        ]

    patch.update(emitter_state_patch(emitter))
    return patch
