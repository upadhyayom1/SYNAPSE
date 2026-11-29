"""Targeted rebuttal routing, mandatory substantive rebuttal verification, and concessions."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Send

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
from app.orchestration.validation import (
    is_substantive_rebuttal_message,
    validate_argument_message,
)
from app.schemas.agent import (
    AgentErrorInfo,
    AgentPhaseRequest,
    AgentPhaseResult,
    ArgumentType,
    ChallengeRecord,
    DebatePhase,
    PhaseOutcome,
    RequestedAction,
)
from app.schemas.common import new_id
from app.schemas.debate import AgentFailureRecord, StopReason
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResult

REBUTTAL_ALLOWED_TOOLS = [
    "get_environment",
    "get_constraints",
    "compare_paths",
    "get_agent_proposal",
    "request_rebuttal",
    "request_round",
]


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
        phase=DebatePhase.REBUTTAL,
    )
    if abort:
        return ctrl_patch

    config = parse_config(state)
    ledger = parse_ledger(state)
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
            1,
            min(2, config.budgets.max_agent_tool_calls),
            0,
        )
        for agent in target_agents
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
                "degraded_reasons": rejected or ["Budget exhausted before rebuttal phase."],
                "budget_ledger": updated_ledger.model_dump(mode="json"),
            }
        )
        return ctrl_patch

    ctrl_patch.update(
        {
            "phase": DebatePhase.REBUTTAL.value,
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
    comparative_mode = bool(state.get("comparative_critique_mode", False))
    deadline_dt = datetime.fromisoformat(state["deadline_at"])
    proposals, candidates, evidence, messages, challenges = build_public_snapshot(state)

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

        req = AgentPhaseRequest(
            session_id=config.session_id,
            attempt=config.attempt,
            round=state["round"],
            phase=DebatePhase.REBUTTAL,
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
            incoming_challenges=incoming,
            identical_path_groups=list(state.get("identical_path_groups", [])),
            comparative_critique_mode=comparative_mode,
            allowed_tools=list(REBUTTAL_ALLOWED_TOOLS),
            budget=alloc_raw,
            deadline_at=deadline_dt,
        )
        sends.append(Send("rebuttal_worker", {"request": req.model_dump(mode="json")}))

    if not sends:
        return "rebuttal_barrier"
    return sends


async def rebuttal_worker_node(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Execute one targeted agent rebuttal call safely."""
    req = AgentPhaseRequest.model_validate(arg["request"])
    result, newly_emitted, pub_failures, ev_degraded = await invoke_agent_safely(req, runtime)
    return worker_staging_patch(
        req.operation_id,
        result,
        newly_emitted,
        pub_failures,
        ev_degraded,
    )


async def rebuttal_barrier_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Validate rebuttals, update challenge registry, and enforce mandatory Round 1 rebuttal."""
    config = parse_config(state)
    ledger = parse_ledger(state)
    emitter = build_emitter(state, runtime)
    expected_rev = config.environment.revision
    current_round = state["round"]
    known_agents = {a.agent_id for a in config.agents}
    comparative_mode = bool(state.get("comparative_critique_mode", False))

    candidates = {k: PathResult.model_validate(v) for k, v in state.get("candidates", {}).items()}
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    all_challenges = {
        k: ChallengeRecord.model_validate(v) for k, v in state.get("challenges", {}).items()
    }
    assignments = state.get("pending_rebuttal_assignments", {})
    staged = state.get("staged_phase_results", {})

    existing_msg_ids = {m["message_id"] for m in state.get("messages", [])}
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
                code=f"REBUTTAL_{res.outcome.value.upper()}",
                message=f"Agent rebuttal ended with '{res.outcome.value}'.",
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=op_id,
                agent_id=agent.agent_id,
                phase=DebatePhase.REBUTTAL,
                round=current_round,
                code=err.code,
                message=err.message,
                outcome=res.outcome,
            )
            new_failures.append(fail.model_dump(mode="json"))
            await emitter.emit(
                event_type=DebateEventType.AGENT_FAILED.value,
                round_num=current_round,
                phase=DebatePhase.REBUTTAL,
                logical_key=f"fail_{op_id}",
                agent_id=agent.agent_id,
                payload={"code": err.code, "message": err.message},
            )
            continue

        incoming_for_agent = {
            ch["challenge_id"]: ChallengeRecord.model_validate(ch)
            for ch in assignments.get(agent.agent_id, [])
        }

        for msg in res.messages:
            if msg.message_id in existing_msg_ids or msg.message_id in seen_batch_msg_ids:
                new_failures.append(
                    AgentFailureRecord(
                        failure_id=new_id("fail"),
                        operation_id=op_id,
                        agent_id=agent.agent_id,
                        phase=DebatePhase.REBUTTAL,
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
                expected_phase=DebatePhase.REBUTTAL,
                expected_round=current_round,
                expected_speaker_id=agent.agent_id,
                expected_revision=expected_rev,
                known_agent_ids=known_agents,
                candidates=candidates,
                evidence_store=evidence_store,
                challenges=all_challenges,
            )
            new_messages.append(validated.model_dump(mode="json"))

            is_substantive = is_substantive_rebuttal_message(
                validated,
                incoming_challenges=incoming_for_agent,
                comparative_critique_mode=comparative_mode,
            )

            if is_substantive:
                substantive_rebuttals_this_round += 1
                await emitter.emit(
                    event_type=DebateEventType.REBUTTAL_COMPLETED.value,
                    round_num=current_round,
                    phase=DebatePhase.REBUTTAL,
                    logical_key=f"reb_{validated.message_id}",
                    agent_id=agent.agent_id,
                    payload=validated.model_dump(mode="json", by_alias=True),
                )

                if validated.response_to and validated.response_to in all_challenges:
                    ch = all_challenges[validated.response_to]
                    if (
                        validated.type == ArgumentType.CONCESSION
                        or validated.requested_action == RequestedAction.CONCEDE
                        or res.request_concession
                    ):
                        ch_updated = ch.model_copy(
                            update={
                                "status": "conceded",
                                "response_message_id": validated.message_id,
                                "resolution_note": (
                                    "Target agent issued an evidence-backed concession."
                                ),
                            }
                        )
                    elif (
                        validated.requested_action == RequestedAction.REFINE
                        or res.refinement_requests
                    ):
                        ch_updated = ch.model_copy(
                            update={
                                "status": "addressed",
                                "response_message_id": validated.message_id,
                                "resolution_note": "Target agent requested candidate refinement.",
                            }
                        )
                    else:
                        ch_updated = ch.model_copy(
                            update={
                                "status": "resolved",
                                "response_message_id": validated.message_id,
                                "resolution_note": "Addressed with verified rebuttal evidence.",
                            }
                        )
                    all_challenges[ch.challenge_id] = ch_updated
                    updated_challenges[ch.challenge_id] = ch_updated.model_dump(mode="json")

        for rr in res.round_requests:
            if (
                rr.agent_id == agent.agent_id
                and rr.round == current_round
                and rr.request_id not in seen_round_req_ids
            ):
                seen_round_req_ids.add(rr.request_id)
                new_round_reqs.append(rr.model_dump(mode="json"))

        for ref in res.refinement_requests:
            if (
                ref.agent_id == agent.agent_id
                and ref.round == current_round
                and ref.request_id not in seen_ref_req_ids
            ):
                seen_ref_req_ids.add(ref.request_id)
                new_refinement_reqs.append(ref.model_dump(mode="json"))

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
