"""Independent parallel proposal dispatch, isolated worker execution, and proposal barrier."""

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
    build_agent_phase_request,
    build_emitter,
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
    compute_identical_path_groups,
    is_substantive_proposal,
)
from app.schemas.agent import SafeAgentError
from app.schemas.common import DebatePhase, ExecutionStatus, new_id, utc_now
from app.schemas.debate import AgentPhaseResult
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResultAdapter, VerificationResultAdapter
from app.schemas.orchestration import (
    AgentFailureRecord,
    DebateStatus,
    ExperimentMode,
    OrchestrationPhase,
    StopReason,
)


async def proposal_dispatch_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Reserve budgets before fan-out and prepare isolated proposal operations."""
    abort, ctrl_patch = await check_boundary_control(
        state,
        runtime,
        phase=OrchestrationPhase.PROPOSAL,
    )
    if abort:
        return ctrl_patch

    config = parse_config(state)
    ledger = parse_ledger(state)
    deadline_dt = datetime.fromisoformat(state["deadline_at"])

    requests_spec = [
        (
            make_operation_id(
                config.session_id,
                config.attempt,
                DebatePhase.PROPOSAL,
                0,
                agent.agent_id,
            ),
            agent.agent_id,
            max(1, min(5, config.budgets.max_agent_model_calls)),
            max(1, min(5, config.budgets.max_agent_tool_calls)),
            0,
        )
        for agent in config.agents
    ]

    reserve_judge = config.experiment_mode == ExperimentMode.COMPETITIVE_DEBATE
    updated_ledger, allocations, rejected = reserve_phase_allocations(
        ledger,
        config.budgets,
        requests_spec,
        deadline_utc=deadline_dt,
        reserve_judge_calls=reserve_judge,
    )

    if not allocations:
        ctrl_patch.update(
            {
                "status": DebateStatus.FAILED.value,
                "stop_reason": StopReason.BUDGET_EXHAUSTED.value,
                "degraded_reasons": rejected or ["Insufficient budget for proposal generation."],
                "budget_ledger": updated_ledger.model_dump(mode="json"),
            }
        )
        return ctrl_patch

    ctrl_patch.update(
        {
            "phase": OrchestrationPhase.PROPOSAL.value,
            "budget_ledger": updated_ledger.model_dump(mode="json"),
            "pending_refinement_targets": {
                op_id: alloc.model_dump(mode="json") for op_id, alloc in allocations.items()
            },
        }
    )
    return ctrl_patch


def fan_out_proposals(state: DebateGraphState) -> list[Send] | str:
    """Create isolated parallel Send tasks for every agent with an allocated proposal budget."""
    if state.get("stop_reason") is not None:
        return "finalize"

    config = parse_config(state)
    allocations = state.get("pending_refinement_targets", {})
    sends: list[Send] = []

    for agent in config.agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.PROPOSAL,
            0,
            agent.agent_id,
        )
        alloc_raw = allocations.get(op_id)
        if alloc_raw is None:
            continue

        req = build_agent_phase_request(
            config=config,
            agent=agent,
            phase=DebatePhase.PROPOSAL,
            round_number=0,
            operation_id=op_id,
            budget=alloc_raw,
        )
        timeout_s = min(config.budgets.per_call_timeout_s, agent.model_profile.timeout_s)
        sends.append(
            Send(
                "proposal_worker",
                {"request": req.model_dump(mode="json"), "call_timeout_s": timeout_s},
            )
        )

    if not sends:
        return "finalize"
    return sends


async def proposal_worker_node(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Execute one isolated agent proposal call and stage result for the barrier."""
    return await execute_worker_phase(arg, runtime)


async def proposal_barrier_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """
    Proposal barrier: wait for all parallel agents, reconcile budgets, validate provenance,
    merge canonical initial proposals, and check substantive proposal threshold.
    """
    config = parse_config(state)
    ledger = parse_ledger(state)
    emitter = build_emitter(state, runtime)
    nav_recorder = runtime.context.navigation_recorder
    expected_rev = config.environment_summary.environment_revision
    staged = state.get("staged_phase_results", {})

    new_proposals: dict[str, dict[str, Any]] = {}
    new_candidates: dict[str, dict[str, Any]] = {}
    new_evidence: dict[str, dict[str, Any]] = {}
    new_failures: list[dict[str, Any]] = []
    new_tools: list[dict[str, Any]] = []
    substantive_agents: list[str] = []

    recorded_cands = nav_recorder.all_candidates() if nav_recorder is not None else {}
    recorded_vers = nav_recorder.all_verifications() if nav_recorder is not None else {}

    # Process deterministically in configured agent_order regardless of completion order
    for agent in config.agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.PROPOSAL,
            0,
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
            await emitter.emit(
                event_type=DebateEventType.TOOL_COMPLETED.value,
                round_num=0,
                phase=OrchestrationPhase.PROPOSAL,
                logical_key=f"tool_{tr.tool_call_id}",
                agent_id=agent.agent_id,
                payload=tr.model_dump(mode="json", by_alias=True),
            )

        if (
            res.operation_id != op_id
            or res.agent_id != agent.agent_id
            or res.phase != DebatePhase.PROPOSAL
        ):
            new_failures.append(
                AgentFailureRecord(
                    failure_id=new_id("fail"),
                    operation_id=op_id,
                    agent_id=agent.agent_id,
                    phase=OrchestrationPhase.PROPOSAL,
                    round_number=0,
                    code="IDENTITY_MISMATCH",
                    message="Returned proposal identity/phase did not match dispatched request.",
                    outcome=ExecutionStatus.INVALID_OUTPUT,
                ).model_dump(mode="json")
            )
            continue

        # Gather candidates generated by this agent during the phase
        agent_candidate_ids = list(dict.fromkeys([
            *res.candidate_ids,
            *res.trace.candidate_ids,
            *([res.proposal.candidate_id] if res.proposal is not None else []),
            *(tr.candidate_id for tr in res.trace.tool_calls if tr.candidate_id),
        ]))
        agent_cands: list[PathResultAdapter] = []
        for cid in agent_candidate_ids:
            cand = recorded_cands.get(cid)
            if cand is not None:
                agent_cands.append(cand)
        if not agent_cands and nav_recorder is not None:
            latest = nav_recorder.latest_candidate_for_agent(agent.agent_id)
            if latest is not None:
                agent_cands.append(latest)

        if res.status != ExecutionStatus.SUCCESS or res.error is not None:
            err = res.error or SafeAgentError(
                code=f"PROPOSAL_{res.status.value.upper()}",
                message=f"Agent proposal terminated with outcome '{res.status.value}'.",
            )
            new_failures.append(
                AgentFailureRecord(
                    failure_id=new_id("fail"),
                    operation_id=op_id,
                    agent_id=agent.agent_id,
                    phase=OrchestrationPhase.PROPOSAL,
                    round_number=0,
                    code=err.code,
                    message=err.message,
                    outcome=res.status,
                ).model_dump(mode="json")
            )
            await emitter.emit(
                event_type=DebateEventType.AGENT_FAILED.value,
                round_num=0,
                phase=OrchestrationPhase.PROPOSAL,
                logical_key=f"fail_{op_id}",
                agent_id=agent.agent_id,
                payload={"code": err.code, "message": err.message, "outcome": res.status.value},
            )
            if not agent_cands:
                continue

        cand_map: dict[str, PathResultAdapter] = {}
        ver_map: dict[str, VerificationResultAdapter] = {}

        for ev_id in [*res.evidence_ids, *res.trace.evidence_ids]:
            ver = recorded_vers.get(ev_id)
            if ver is not None and ver.environment_revision == expected_rev:
                ver_map[ver.evidence_id] = ver

        for cand in agent_cands:
            if cand.agent_id != agent.agent_id:
                new_failures.append(
                    AgentFailureRecord(
                        failure_id=new_id("fail"),
                        operation_id=op_id,
                        agent_id=agent.agent_id,
                        phase=OrchestrationPhase.PROPOSAL,
                        round_number=0,
                        code="WRONG_AGENT_CANDIDATE",
                        message=(
                            f"Agent emitted candidate '{cand.candidate_id}' "
                            "with mismatched agent_id."
                        ),
                        outcome=ExecutionStatus.INVALID_OUTPUT,
                    ).model_dump(mode="json")
                )
                continue
            if cand.environment_revision != expected_rev:
                new_failures.append(
                    AgentFailureRecord(
                        failure_id=new_id("fail"),
                        operation_id=op_id,
                        agent_id=agent.agent_id,
                        phase=OrchestrationPhase.PROPOSAL,
                        round_number=0,
                        code="STALE_REVISION_CANDIDATE",
                        message=(
                            f"Candidate '{cand.candidate_id}' has stale revision "
                            f"{cand.environment_revision}."
                        ),
                        outcome=ExecutionStatus.INVALID_OUTPUT,
                    ).model_dump(mode="json")
                )
                continue

            ver_obj = (
                ver_map.get(cand.verification.evidence_id) if cand.verification else None
            ) or cand.verification
            if ver_obj is None or ver_obj.environment_revision != expected_rev:
                continue

            ev_rec = EvidenceRecord(
                evidence_id=ver_obj.evidence_id,
                candidate_id=cand.candidate_id,
                agent_id=agent.agent_id,
                environment_revision=expected_rev,
                verification=ver_obj,
                source_tool="generate_path",
                operation_id=op_id,
                created_at=utc_now(),
            )
            cand_map[cand.candidate_id] = cand
            ver_map[ver_obj.evidence_id] = ver_obj
            new_candidates[cand.candidate_id] = cand.model_dump(mode="json")
            new_evidence[ev_rec.evidence_id] = ev_rec.model_dump(mode="json")

            await emitter.emit(
                event_type=DebateEventType.PATH_GENERATED.value,
                round_num=0,
                phase=OrchestrationPhase.PROPOSAL,
                logical_key=f"path_gen_{cand.candidate_id}",
                agent_id=agent.agent_id,
                payload={
                    "candidateId": cand.candidate_id,
                    "revision": cand.revision,
                    "algorithm": cand.algorithm.value,
                    "objective": cand.objective.value,
                    "status": cand.status.value,
                    "path": [p.model_dump(mode="json") for p in cand.path] if cand.path else None,
                    "pathHash": cand.path_hash,
                },
            )
            await emitter.emit(
                event_type=DebateEventType.PATH_VERIFIED.value,
                round_num=0,
                phase=OrchestrationPhase.PROPOSAL,
                logical_key=f"path_ver_{ver_obj.evidence_id}",
                agent_id=agent.agent_id,
                payload={
                    "candidateId": cand.candidate_id,
                    "evidenceId": ver_obj.evidence_id,
                    "valid": ver_obj.valid,
                    "metrics": ver_obj.metrics.model_dump(mode="json", by_alias=True)
                    if ver_obj.metrics
                    else None,
                    "violations": [
                        v.model_dump(mode="json", by_alias=True) for v in ver_obj.violations
                    ],
                },
            )

        prop = res.proposal
        if (
            prop is not None
            and prop.agent_id == agent.agent_id
            and prop.environment_revision == expected_rev
        ):
            prop_cand = cand_map.get(prop.candidate_id)
            prop_ver = (
                ver_map.get(prop_cand.verification.evidence_id)
                if prop_cand is not None and prop_cand.verification is not None
                else None
            )
            ok, reason = is_substantive_proposal(
                prop,
                prop_cand,
                prop_ver,
                expected_revision=expected_rev,
            )
            if ok:
                new_proposals[agent.agent_id] = prop.model_dump(mode="json")
                substantive_agents.append(agent.agent_id)
                await emitter.emit(
                    event_type=DebateEventType.PROPOSAL_RECEIVED.value,
                    round_num=0,
                    phase=OrchestrationPhase.PROPOSAL,
                    logical_key=f"prop_{prop.proposal_id}",
                    agent_id=agent.agent_id,
                    payload={
                        "proposalId": prop.proposal_id,
                        "candidateId": prop.candidate_id,
                        "objective": prop.objective.value,
                        "evidenceIds": prop.evidence_ids,
                        "strategySummary": prop.strategy_summary,
                    },
                )
            else:
                new_failures.append(
                    AgentFailureRecord(
                        failure_id=new_id("fail"),
                        operation_id=op_id,
                        agent_id=agent.agent_id,
                        phase=OrchestrationPhase.PROPOSAL,
                        round_number=0,
                        code="NON_SUBSTANTIVE_PROPOSAL",
                        message=reason,
                        outcome=ExecutionStatus.NO_CANDIDATE,
                    ).model_dump(mode="json")
                )

    parsed_candidates = {k: PathResultAdapter.model_validate(v) for k, v in new_candidates.items()}
    identical_groups = compute_identical_path_groups(parsed_candidates)
    notes: list[str] = []
    if identical_groups:
        notes.append(
            f"Identical path geometry observed across candidate groups: {identical_groups}; "
            "agents must not describe identical routes as geometrically distinct."
        )

    patch: dict[str, Any] = {
        "phase": OrchestrationPhase.BARRIER.value,
        "staged_phase_results": {"__clear__": True},
        "pending_refinement_targets": {},
        "budget_ledger": ledger.model_dump(mode="json"),
        "initial_proposals": new_proposals,
        "candidates": new_candidates,
        "evidence": new_evidence,
        "failures": new_failures,
        "tool_records": new_tools,
        "identical_path_groups": identical_groups,
        "notes": notes,
    }

    if config.experiment_mode == ExperimentMode.COMPETITIVE_DEBATE:
        if len(substantive_agents) < 2:
            patch["is_degraded"] = True
            patch["stop_reason"] = StopReason.INSUFFICIENT_PROPOSALS.value
            if len(substantive_agents) == 0:
                patch["status"] = DebateStatus.FAILED.value
                patch["degraded_reasons"] = [
                    "Competitive debate failed: zero substantive proposals survived the barrier."
                ]
            else:
                patch["status"] = DebateStatus.COMPLETED_DEGRADED.value
                patch["degraded_reasons"] = [
                    f"Competitive debate degraded: only {len(substantive_agents)} "
                    "substantive proposal(s) survived the barrier (minimum 2 required)."
                ]
        elif len(substantive_agents) < len(config.agents):
            patch["is_degraded"] = True
            patch["degraded_reasons"] = [
                f"{len(config.agents) - len(substantive_agents)} agent(s) "
                "failed during proposal phase."
            ]
    else:
        if len(substantive_agents) == 0:
            patch["degraded_reasons"] = ["Baseline run produced zero substantive candidates."]

    patch.update(emitter_state_patch(emitter))
    return patch


def route_after_proposal_barrier(state: DebateGraphState) -> str:
    """Route to debate round, baseline evaluation, or degraded insufficient-proposal outcome."""
    config = parse_config(state)
    if state.get("stop_reason") == StopReason.INSUFFICIENT_PROPOSALS.value:
        return "degraded_insufficient"
    if config.bypass_debate or config.experiment_mode != ExperimentMode.COMPETITIVE_DEBATE:
        return "evaluation"
    return "round_start"
