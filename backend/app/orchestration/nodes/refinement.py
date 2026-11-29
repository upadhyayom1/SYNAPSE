"""Evidence-driven candidate refinement coordination preserving original candidates and lineage."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Send

from app.orchestration.budgets import (
    agent_remaining_refinements,
    make_operation_id,
    reconcile_operation_usage,
    reserve_phase_allocations,
    total_committed_refinements,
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
from app.schemas.agent import (
    AgentErrorInfo,
    AgentPhaseRequest,
    AgentPhaseResult,
    ChallengeRecord,
    DebatePhase,
    PhaseOutcome,
    RefinementRequest,
)
from app.schemas.common import new_id, stable_digest, utc_now
from app.schemas.debate import AgentFailureRecord
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathOutcome, PathResult, VerificationResult

REFINEMENT_ALLOWED_TOOLS = [
    "get_environment",
    "get_constraints",
    "generate_path",
    "evaluate_path",
    "compare_paths",
    "submit_proposal",
]


def _refinement_signature(req: RefinementRequest) -> str:
    return stable_digest(
        req.agent_id,
        req.parent_candidate_id,
        sorted(req.challenge_ids),
        req.suggested_planner.value if req.suggested_planner else "",
        sorted(req.suggested_objective_params.items()),
        length=16,
    )


async def refinement_dispatch_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Authorize evidence-backed refinement requests within round, budget, and progress guards."""
    if state.get("stop_reason") is not None:
        return {"pending_refinement_targets": {}}

    abort, ctrl_patch = await check_boundary_control(
        state,
        runtime,
        phase=DebatePhase.REFINEMENT,
    )
    if abort:
        ctrl_patch["pending_refinement_targets"] = {}
        return ctrl_patch

    config = parse_config(state)
    ledger = parse_ledger(state)
    current_round = state["round"]
    candidates = {k: PathResult.model_validate(v) for k, v in state.get("candidates", {}).items()}
    attempted_sigs = set(state.get("attempted_refinement_signatures", []))

    # Collect explicit RefinementRequests for this round
    raw_reqs = [
        RefinementRequest.model_validate(r)
        for r in state.get("refinement_requests", [])
        if int(r.get("round", 0)) == current_round
    ]
    by_agent: dict[str, RefinementRequest] = {}
    for req in raw_reqs:
        if req.agent_id not in by_agent:
            by_agent[req.agent_id] = req

    # Also synthesize refinement candidates from open/addressed challenges requesting REFINE
    for ch_raw in state.get("challenges", {}).values():
        ch = ChallengeRecord.model_validate(ch_raw)
        if (
            ch.status in ("open", "addressed")
            and ch.requested_action.value == "refine"
            and ch.target_agent_id not in by_agent
            and ch.target_candidate_id in candidates
        ):
                by_agent[ch.target_agent_id] = RefinementRequest(
                    request_id=new_id("ref"),
                    agent_id=ch.target_agent_id,
                    round=current_round,
                    parent_candidate_id=ch.target_candidate_id,
                    challenge_ids=[ch.challenge_id],
                    reason=ch.explanation,
                )

    authorized_reqs: dict[str, RefinementRequest] = {}
    requests_spec: list[tuple[str, str, int, int, int]] = []
    new_sigs: list[str] = []

    for agent in config.agents:
        req = by_agent.get(agent.agent_id)
        if req is None:
            continue
        parent = candidates.get(req.parent_candidate_id)
        if parent is None or parent.agent_id != agent.agent_id:
            continue
        if parent.environment_revision != config.environment.revision:
            continue

        sig = _refinement_signature(req)
        if sig in attempted_sigs:
            continue

        if (
            config.budgets.max_refinement_attempts - total_committed_refinements(ledger) <= 0
            or agent_remaining_refinements(ledger, config.budgets, agent.agent_id) <= 0
        ):
            continue

        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.REFINEMENT,
            current_round,
            agent.agent_id,
        )
        authorized_reqs[op_id] = req
        new_sigs.append(sig)
        requests_spec.append(
            (
                op_id,
                agent.agent_id,
                min(2, config.budgets.max_agent_model_calls),
                min(4, config.budgets.max_agent_tool_calls),
                1,
            )
        )

    if not requests_spec:
        ctrl_patch["pending_refinement_targets"] = {}
        return ctrl_patch

    updated_ledger, allocations, _rejected = reserve_phase_allocations(
        ledger,
        config.budgets,
        requests_spec,
        timeout_s=config.budgets.per_call_timeout_s,
        reserve_judge_calls=True,
    )

    pending_targets: dict[str, dict[str, Any]] = {}
    for op_id, alloc in allocations.items():
        pending_targets[op_id] = {
            "budget": alloc.model_dump(mode="json"),
            "refinement": authorized_reqs[op_id].model_dump(mode="json"),
        }

    ctrl_patch.update(
        {
            "phase": DebatePhase.REFINEMENT.value,
            "budget_ledger": updated_ledger.model_dump(mode="json"),
            "pending_refinement_targets": pending_targets,
            "attempted_refinement_signatures": new_sigs,
        }
    )
    return ctrl_patch


def fan_out_refinements(state: DebateGraphState) -> list[Send] | str:
    """Fan out authorized candidate refinements or skip directly to decide_round."""
    if state.get("stop_reason") == "cancelled":
        return "finalize"

    pending = state.get("pending_refinement_targets", {})
    if not pending:
        return "decide_round"

    config = parse_config(state)
    deadline_dt = datetime.fromisoformat(state["deadline_at"])
    proposals, candidates, evidence, messages, challenges = build_public_snapshot(state)

    sends: list[Send] = []
    for agent in config.agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.REFINEMENT,
            state["round"],
            agent.agent_id,
        )
        entry = pending.get(op_id)
        if entry is None:
            continue

        ref_req = RefinementRequest.model_validate(entry["refinement"])
        incoming = [ch for ch in challenges if ch.challenge_id in ref_req.challenge_ids]
        req = AgentPhaseRequest(
            session_id=config.session_id,
            attempt=config.attempt,
            round=state["round"],
            phase=DebatePhase.REFINEMENT,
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
            target_refinement=ref_req,
            identical_path_groups=list(state.get("identical_path_groups", [])),
            allowed_tools=list(REFINEMENT_ALLOWED_TOOLS),
            budget=entry["budget"],
            deadline_at=deadline_dt,
        )
        sends.append(Send("refinement_worker", {"request": req.model_dump(mode="json")}))

    if not sends:
        return "decide_round"
    return sends


async def refinement_worker_node(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Execute one agent refinement invocation safely."""
    req = AgentPhaseRequest.model_validate(arg["request"])
    result, newly_emitted, pub_failures, ev_degraded = await invoke_agent_safely(req, runtime)
    return worker_staging_patch(
        req.operation_id,
        result,
        newly_emitted,
        pub_failures,
        ev_degraded,
    )


async def refinement_barrier_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Merge verified revised candidates preserving parent linkage and all prior candidates."""
    config = parse_config(state)
    ledger = parse_ledger(state)
    emitter = build_emitter(state, runtime)
    expected_rev = config.environment.revision
    current_round = state["round"]

    existing_candidates = {
        k: PathResult.model_validate(v) for k, v in state.get("candidates", {}).items()
    }
    existing_challenges = {
        k: ChallengeRecord.model_validate(v) for k, v in state.get("challenges", {}).items()
    }
    pending = state.get("pending_refinement_targets", {})
    staged = state.get("staged_phase_results", {})

    new_candidates: dict[str, dict[str, Any]] = {}
    new_evidence: dict[str, dict[str, Any]] = {}
    updated_challenges: dict[str, dict[str, Any]] = {}
    new_failures: list[dict[str, Any]] = []
    new_tools: list[dict[str, Any]] = []

    for agent in config.agents:
        op_id = make_operation_id(
            config.session_id,
            config.attempt,
            DebatePhase.REFINEMENT,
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
            is_refinement=True,
        )

        for tr in res.tool_records:
            new_tools.append(tr.model_dump(mode="json"))

        if (
            res.outcome not in (PhaseOutcome.SUCCESS, PhaseOutcome.NO_CANDIDATE)
            or res.error is not None
        ):
            err = res.error or AgentErrorInfo(
                code=f"REFINEMENT_{res.outcome.value.upper()}",
                message=f"Agent refinement ended with '{res.outcome.value}'.",
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=op_id,
                agent_id=agent.agent_id,
                phase=DebatePhase.REFINEMENT,
                round=current_round,
                code=err.code,
                message=err.message,
                outcome=res.outcome,
            )
            new_failures.append(fail.model_dump(mode="json"))
            continue

        ref_entry = pending.get(op_id, {}).get("refinement")
        expected_parent_id = (
            ref_entry.get("parent_candidate_id") if isinstance(ref_entry, dict) else None
        )
        challenge_ids = ref_entry.get("challenge_ids", []) if isinstance(ref_entry, dict) else []

        ver_map: dict[str, VerificationResult] = {
            ver.evidence_id: ver
            for ver in res.new_evidence
            if ver.environment_revision == expected_rev
        }

        for cand in res.new_candidates:
            if cand.agent_id != agent.agent_id or cand.environment_revision != expected_rev:
                continue
            if cand.candidate_id in existing_candidates or cand.candidate_id == expected_parent_id:
                continue

            ver_obj = ver_map.get(cand.verification.evidence_id) or cand.verification
            if ver_obj.environment_revision != expected_rev:
                continue

            parent_id = cand.parent_candidate_id or expected_parent_id
            if parent_id is None or parent_id not in existing_candidates:
                continue

            linked_cand = cand.model_copy(
                update={
                    "parent_candidate_id": parent_id,
                    "revision": max(cand.revision, existing_candidates[parent_id].revision + 1),
                }
            )
            ev_rec = EvidenceRecord(
                evidence_id=ver_obj.evidence_id,
                candidate_id=linked_cand.candidate_id,
                agent_id=agent.agent_id,
                environment_revision=expected_rev,
                verification=ver_obj,
                source_tool="generate_path",
                operation_id=op_id,
                created_at=utc_now(),
            )
            new_candidates[linked_cand.candidate_id] = linked_cand.model_dump(mode="json")
            new_evidence[ev_rec.evidence_id] = ev_rec.model_dump(mode="json")

            await emitter.emit(
                event_type=DebateEventType.PATH_GENERATED.value,
                round_num=current_round,
                phase=DebatePhase.REFINEMENT,
                logical_key=f"path_gen_{linked_cand.candidate_id}",
                agent_id=agent.agent_id,
                payload={
                    "candidateId": linked_cand.candidate_id,
                    "parentCandidateId": parent_id,
                    "revision": linked_cand.revision,
                    "path": linked_cand.path,
                    "outcome": linked_cand.outcome.value,
                },
            )
            await emitter.emit(
                event_type=DebateEventType.PATH_VERIFIED.value,
                round_num=current_round,
                phase=DebatePhase.REFINEMENT,
                logical_key=f"path_ver_{ver_obj.evidence_id}",
                agent_id=agent.agent_id,
                payload={
                    "candidateId": linked_cand.candidate_id,
                    "evidenceId": ver_obj.evidence_id,
                    "valid": ver_obj.valid,
                    "metrics": ver_obj.metrics.model_dump(mode="json", by_alias=True)
                    if ver_obj.metrics
                    else None,
                },
            )
            await emitter.emit(
                event_type=DebateEventType.PROPOSAL_REVISED.value,
                round_num=current_round,
                phase=DebatePhase.REFINEMENT,
                logical_key=f"rev_{linked_cand.candidate_id}",
                agent_id=agent.agent_id,
                payload={
                    "newCandidateId": linked_cand.candidate_id,
                    "parentCandidateId": parent_id,
                    "revision": linked_cand.revision,
                    "evidenceId": ver_obj.evidence_id,
                },
            )

            if ver_obj.valid and linked_cand.outcome == PathOutcome.FOUND:
                for ch_id in challenge_ids:
                    ch = existing_challenges.get(ch_id)
                    if ch is not None and ch.status in ("open", "addressed"):
                        ch_res = ch.model_copy(
                            update={
                                "status": "resolved",
                                "resolution_note": (
                                    "Addressed by verified revised candidate "
                                    f"'{linked_cand.candidate_id}'."
                                ),
                            }
                        )
                        existing_challenges[ch_id] = ch_res
                        updated_challenges[ch_id] = ch_res.model_dump(mode="json")

    patch: dict[str, Any] = {
        "staged_phase_results": {"__clear__": True},
        "pending_refinement_targets": {},
        "budget_ledger": ledger.model_dump(mode="json"),
        "candidates": new_candidates,
        "evidence": new_evidence,
        "challenges": updated_challenges,
        "failures": new_failures,
        "tool_records": new_tools,
    }
    patch.update(emitter_state_patch(emitter))
    return patch
