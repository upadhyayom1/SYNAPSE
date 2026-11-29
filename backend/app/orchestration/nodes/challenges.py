"""Targeted challenge dispatch, validation, duplicate detection, and issue registry update."""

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
    validate_argument_message,
    validate_challenge_record,
)
from app.schemas.agent import (
    AgentErrorInfo,
    AgentPhaseRequest,
    AgentPhaseResult,
    Argument,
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

CHALLENGE_ALLOWED_TOOLS = [
    "get_environment",
    "get_constraints",
    "compare_paths",
    "get_agent_proposal",
    "request_rebuttal",
]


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
        phase=DebatePhase.CHALLENGE,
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
                DebatePhase.CHALLENGE,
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
                "degraded_reasons": rejected or ["Budget exhausted before challenge phase."],
                "budget_ledger": updated_ledger.model_dump(mode="json"),
            }
        )
        return ctrl_patch

    ctrl_patch.update(
        {
            "phase": DebatePhase.CHALLENGE.value,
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
    deadline_dt = datetime.fromisoformat(state["deadline_at"])
    proposals, candidates, evidence, messages, challenges = build_public_snapshot(state)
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

        req = AgentPhaseRequest(
            session_id=config.session_id,
            attempt=config.attempt,
            round=state["round"],
            phase=DebatePhase.CHALLENGE,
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
            allowed_tools=list(CHALLENGE_ALLOWED_TOOLS),
            budget=alloc_raw,
            deadline_at=deadline_dt,
        )
        sends.append(Send("challenge_worker", {"request": req.model_dump(mode="json")}))

    if not sends:
        return "evaluation"
    return sends


async def challenge_worker_node(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Execute one agent challenge call safely."""
    req = AgentPhaseRequest.model_validate(arg["request"])
    result, newly_emitted, pub_failures, ev_degraded = await invoke_agent_safely(req, runtime)
    return worker_staging_patch(
        req.operation_id,
        result,
        newly_emitted,
        pub_failures,
        ev_degraded,
    )


async def challenge_barrier_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Validate targeted challenges, prevent duplicates, and route assignments to target agents."""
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
    existing_messages = {
        m["message_id"]: Argument.model_validate(m) for m in state.get("messages", [])
    }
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
                code=f"CHALLENGE_{res.outcome.value.upper()}",
                message=f"Agent challenge ended with '{res.outcome.value}'.",
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=op_id,
                agent_id=agent.agent_id,
                phase=DebatePhase.CHALLENGE,
                round=current_round,
                code=err.code,
                message=err.message,
                outcome=res.outcome,
            )
            new_failures.append(fail.model_dump(mode="json"))
            await emitter.emit(
                event_type=DebateEventType.AGENT_FAILED.value,
                round_num=current_round,
                phase=DebatePhase.CHALLENGE,
                logical_key=f"fail_{op_id}",
                agent_id=agent.agent_id,
                payload={"code": err.code, "message": err.message},
            )
            continue

        candidate_challenges = list(res.challenges)
        # Interop: convert CHALLENGE-typed Argument without ChallengeRecord cleanly.
        for msg in res.messages:
            if msg.type == ArgumentType.CHALLENGE and not res.challenges and msg.target_agent_id:
                candidate_challenges.append(
                    ChallengeRecord(
                        challenge_id=f"ch_{msg.message_id}",
                        round=current_round,
                        challenger_agent_id=agent.agent_id,
                        target_agent_id=msg.target_agent_id,
                        target_candidate_id=msg.target_candidate_id,
                        target_message_id=msg.response_to,
                        evidence_ids=msg.evidence_ids,
                        claims=msg.claims,
                        explanation=msg.summary,
                        requested_action=(
                            msg.requested_action
                            if msg.requested_action != RequestedAction.NONE
                            else RequestedAction.DEFEND
                        ),
                        environment_revision=expected_rev,
                    )
                )
            else:
                seq += 1
                validated_msg = validate_argument_message(
                    msg.model_copy(update={"sequence": seq}),
                    expected_phase=DebatePhase.CHALLENGE,
                    expected_round=current_round,
                    expected_speaker_id=agent.agent_id,
                    expected_revision=expected_rev,
                    known_agent_ids=known_agents,
                    candidates=candidates,
                    evidence_store=evidence_store,
                )
                new_messages.append(validated_msg.model_dump(mode="json"))

        for ch in candidate_challenges:
            checked, accepted, _reason = validate_challenge_record(
                ch,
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
                    phase=DebatePhase.CHALLENGE,
                    logical_key=f"ch_{checked.challenge_id}",
                    agent_id=agent.agent_id,
                    payload=checked.model_dump(mode="json", by_alias=True),
                )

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
