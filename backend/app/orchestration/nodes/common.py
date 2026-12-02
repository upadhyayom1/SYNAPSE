"""Shared node helpers for event emission, cooperative control, and safe worker calls."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app.orchestration.conditions import apply_human_interventions
from app.orchestration.events import EventEmitter
from app.orchestration.state import DebateGraphState, GraphRuntimeContext, parse_config
from app.schemas.agent import AgentConfig, ExecutionBudget, SafeAgentError, UsageMetrics
from app.schemas.common import DebatePhase, ExecutionStatus, utc_now
from app.schemas.debate import AgentPhaseRequest, AgentPhaseResult, AgentProposal
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResultAdapter, VerificationResultAdapter
from app.schemas.orchestration import (
    AgentFailureRecord,
    ChallengeRecord,
    DebateConfig,
    DebateStatus,
    OrchestrationPhase,
    StopReason,
)
from app.schemas.trace import AgentExecutionTrace, ToolCallRecord


def build_emitter(state: DebateGraphState, runtime: Runtime[GraphRuntimeContext]) -> EventEmitter:
    """Construct an EventEmitter synchronized with already-emitted event IDs in state."""
    return EventEmitter(
        runtime.context.event_sink,
        session_id=state["session_id"],
        attempt=state["attempt"],
        environment_revision=state["environment_revision"],
        initial_emitted_ids=state.get("emitted_event_ids", []),
    )


def emitter_state_patch(emitter: EventEmitter) -> dict[str, Any]:
    """Return graph state patch capturing newly emitted IDs and any publish failures."""
    patch: dict[str, Any] = {}
    if emitter.newly_emitted_ids:
        patch["emitted_event_ids"] = list(emitter.newly_emitted_ids)
    if emitter.publish_failures:
        patch["event_delivery_degraded"] = True
        patch["failures"] = [f.model_dump(mode="json") for f in emitter.publish_failures]
    return patch


async def check_boundary_control(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
    *,
    phase: OrchestrationPhase,
) -> tuple[bool, dict[str, Any]]:
    """
    Check cancellation, pause/resume, deadline, and queued human interventions at a safe boundary.

    Returns `(should_abort, state_patch)`.
    """
    deps = runtime.context
    config = parse_config(state)
    emitter = build_emitter(state, runtime)
    patch: dict[str, Any] = {"phase": phase.value}

    if await deps.control.is_cancelled(state["session_id"], state["attempt"]):
        await emitter.emit(
            event_type=DebateEventType.CANCELLATION_DETECTED.value,
            round_num=state["round"],
            phase=phase,
            logical_key=f"cancel_{phase.value}_r{state['round']}",
            payload={"phase": phase.value, "round": state["round"]},
        )
        patch.update(
            {
                "status": DebateStatus.CANCELLED.value,
                "stop_reason": StopReason.CANCELLED.value,
            }
        )
        patch.update(emitter_state_patch(emitter))
        return True, patch

    deadline_dt = datetime.fromisoformat(state["deadline_at"])
    now = utc_now()
    if now >= deadline_dt:
        patch["stop_reason"] = StopReason.DEADLINE_EXCEEDED.value
        patch["degraded_reasons"] = [f"Execution deadline exceeded prior to phase '{phase.value}'."]
        patch.update(emitter_state_patch(emitter))
        return True, patch

    if await deps.control.is_paused(state["session_id"], state["attempt"]):
        await emitter.emit(
            event_type=DebateEventType.DEBATE_PAUSED.value,
            round_num=state["round"],
            phase=phase,
            logical_key=f"paused_{phase.value}_r{state['round']}",
            payload={"phase": phase.value, "round": state["round"]},
        )
        if config.pause_mode == "interrupt":
            resume_payload = interrupt(
                {
                    "reason": "cooperative_pause",
                    "sessionId": state["session_id"],
                    "phase": phase.value,
                    "round": state["round"],
                }
            )
            await emitter.emit(
                event_type=DebateEventType.DEBATE_RESUMED.value,
                round_num=state["round"],
                phase=phase,
                logical_key=f"resumed_{phase.value}_r{state['round']}",
                payload={"phase": phase.value, "round": state["round"], "resume": resume_payload},
            )
        else:
            remaining = max(0.05, (deadline_dt - utc_now()).total_seconds())
            resumed = await deps.control.wait_if_paused(
                state["session_id"],
                state["attempt"],
                timeout_s=remaining,
            )
            if not resumed:
                if await deps.control.is_cancelled(state["session_id"], state["attempt"]):
                    await emitter.emit(
                        event_type=DebateEventType.CANCELLATION_DETECTED.value,
                        round_num=state["round"],
                        phase=phase,
                        logical_key=f"cancel_during_pause_{phase.value}_r{state['round']}",
                        payload={"phase": phase.value, "round": state["round"]},
                    )
                    patch.update(
                        {
                            "status": DebateStatus.CANCELLED.value,
                            "stop_reason": StopReason.CANCELLED.value,
                        }
                    )
                else:
                    patch["stop_reason"] = StopReason.DEADLINE_EXCEEDED.value
                    patch["degraded_reasons"] = ["Execution deadline expired while paused."]
                patch.update(emitter_state_patch(emitter))
                return True, patch

            await emitter.emit(
                event_type=DebateEventType.DEBATE_RESUMED.value,
                round_num=state["round"],
                phase=phase,
                logical_key=f"resumed_{phase.value}_r{state['round']}",
                payload={"phase": phase.value, "round": state["round"]},
            )

    interventions = await deps.control.poll_interventions(state["session_id"], state["attempt"])
    if interventions:
        int_patch = await apply_human_interventions(interventions, state, emitter)
        for k, v in int_patch.items():
            patch[k] = v

    patch.update(emitter_state_patch(emitter))
    return False, patch


def _error_phase_result(
    request: AgentPhaseRequest,
    *,
    status: ExecutionStatus,
    usage: UsageMetrics,
    error: SafeAgentError,
) -> AgentPhaseResult:
    trace = AgentExecutionTrace(
        operation_id=request.operation_id,
        session_id=request.session_id,
        agent_id=request.agent_config.agent_id,
        phase=request.phase,
        round_number=request.round_number,
        status=status,
        usage=usage,
        error=error,
    )
    return AgentPhaseResult(
        operation_id=request.operation_id,
        session_id=request.session_id,
        agent_id=request.agent_config.agent_id,
        phase=request.phase,
        round_number=request.round_number,
        status=status,
        usage=usage,
        trace=trace,
        error=error,
    )


async def invoke_agent_safely(
    request: AgentPhaseRequest,
    runtime: Runtime[GraphRuntimeContext],
    *,
    call_timeout_s: float = 30.0,
) -> tuple[AgentPhaseResult, list[str], list[AgentFailureRecord], bool]:
    """
    Invoke Member 1 AgentRuntime safely inside concurrency semaphore and deadline bounds.

    Returns `(AgentPhaseResult, newly_emitted_event_ids, publish_failures, event_degraded)`.
    """
    deps = runtime.context
    emitter = EventEmitter(
        deps.event_sink,
        session_id=request.session_id,
        attempt=request.attempt,
        environment_revision=request.environment_revision,
    )
    agent_id = request.agent_config.agent_id

    if await deps.control.is_cancelled(request.session_id, request.attempt):
        return (
            _error_phase_result(
                request,
                status=ExecutionStatus.CANCELLED,
                usage=UsageMetrics(),
                error=SafeAgentError(
                    code="CANCELLED_BEFORE_EXECUTION",
                    message="Execution cancelled prior to launching agent call.",
                    retryable=False,
                    phase=request.phase,
                ),
            ),
            emitter.newly_emitted_ids,
            emitter.publish_failures,
            bool(emitter.publish_failures),
        )

    deadline_dt = request.budget.deadline_utc or deps.deadline_dt
    remaining_deadline_s = (deadline_dt - utc_now()).total_seconds()
    if remaining_deadline_s <= 0.0:
        return (
            _error_phase_result(
                request,
                status=ExecutionStatus.BUDGET_EXHAUSTED,
                usage=UsageMetrics(),
                error=SafeAgentError(
                    code="DEADLINE_EXCEEDED",
                    message="Execution deadline expired prior to launching agent call.",
                    retryable=False,
                    phase=request.phase,
                ),
            ),
            emitter.newly_emitted_ids,
            emitter.publish_failures,
            bool(emitter.publish_failures),
        )

    async with deps.concurrency_semaphore:
        if await deps.control.is_cancelled(request.session_id, request.attempt):
            return (
                _error_phase_result(
                    request,
                    status=ExecutionStatus.CANCELLED,
                    usage=UsageMetrics(),
                    error=SafeAgentError(
                        code="CANCELLED_IN_QUEUE",
                        message="Execution cancelled while waiting for concurrency slot.",
                        retryable=False,
                        phase=request.phase,
                    ),
                ),
                emitter.newly_emitted_ids,
                emitter.publish_failures,
                bool(emitter.publish_failures),
            )

        await emitter.emit(
            event_type=DebateEventType.AGENT_STARTED.value,
            round_num=request.round_number,
            phase=request.phase,
            logical_key=f"agent_start_{request.operation_id}",
            agent_id=agent_id,
            payload={
                "operationId": request.operation_id,
                "phase": request.phase.value,
                "round": request.round_number,
            },
        )

        started_at = utc_now()
        effective_timeout = max(
            0.0, min(call_timeout_s, (deadline_dt - started_at).total_seconds())
        )
        bounded_request = request.model_copy(update={
            "budget": request.budget.model_copy(update={
                "deadline_utc": started_at + timedelta(seconds=effective_timeout),
            }),
        })
        try:
            result = await asyncio.wait_for(
                deps.runtime.execute(bounded_request), timeout=effective_timeout
            )
            return (
                result,
                emitter.newly_emitted_ids,
                emitter.publish_failures,
                bool(emitter.publish_failures),
            )
        except TimeoutError:
            return (
                _error_phase_result(
                    request,
                    status=ExecutionStatus.BUDGET_EXHAUSTED,
                    usage=UsageMetrics(model_calls=1),
                    error=SafeAgentError(
                        code="AGENT_TIMEOUT",
                        message=f"Agent invocation timed out after {effective_timeout:.2f}s.",
                        retryable=True,
                        phase=request.phase,
                    ),
                ),
                emitter.newly_emitted_ids,
                emitter.publish_failures,
                bool(emitter.publish_failures),
            )
        except Exception as exc:
            return (
                _error_phase_result(
                    request,
                    status=ExecutionStatus.PROVIDER_ERROR,
                    usage=UsageMetrics(model_calls=1),
                    error=SafeAgentError(
                        code="AGENT_RUNTIME_EXCEPTION",
                        message=f"Agent invocation raised {type(exc).__name__}: {exc}",
                        retryable=False,
                        phase=request.phase,
                    ),
                ),
                emitter.newly_emitted_ids,
                emitter.publish_failures,
                bool(emitter.publish_failures),
            )


def worker_staging_patch(
    operation_id: str,
    result: AgentPhaseResult,
    newly_emitted: list[str],
    pub_failures: list[AgentFailureRecord],
    event_degraded: bool,
) -> dict[str, Any]:
    """Build standard staging state patch returned by parallel Send worker nodes."""
    patch: dict[str, Any] = {
        "staged_phase_results": {operation_id: result.model_dump(mode="json")},
    }
    if newly_emitted:
        patch["emitted_event_ids"] = newly_emitted
    if pub_failures:
        patch["failures"] = [f.model_dump(mode="json") for f in pub_failures]
    if event_degraded:
        patch["event_delivery_degraded"] = True
    return patch


async def execute_worker_phase(
    arg: dict[str, Any],
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Shared worker execution wrapper honoring both per-call budget and model timeout."""
    req = AgentPhaseRequest.model_validate(arg["request"])
    timeout_s = float(arg.get("call_timeout_s", req.agent_config.model_profile.timeout_s))
    result, newly_emitted, pub_failures, ev_degraded = await invoke_agent_safely(
        req,
        runtime,
        call_timeout_s=timeout_s,
    )
    return worker_staging_patch(
        req.operation_id,
        result,
        newly_emitted,
        pub_failures,
        ev_degraded,
    )


def scope_tool_records(
    tool_calls: list[ToolCallRecord],
    *,
    operation_id: str,
) -> list[ToolCallRecord]:
    """Scope LLM-provided tool_call_ids by operation_id and index to avoid cross-agent conflicts."""
    scoped: list[ToolCallRecord] = []
    prefix = f"{operation_id}:"
    for idx, tr in enumerate(tool_calls):
        if tr.tool_call_id.startswith(prefix):
            scoped.append(tr)
        else:
            scoped_id = f"{operation_id}:{idx}:{tr.tool_call_id}"[:128]
            scoped.append(tr.model_copy(update={"tool_call_id": scoped_id}))
    return scoped


def build_public_snapshot(
    state: DebateGraphState,
) -> tuple[
    dict[str, AgentProposal],
    dict[str, PathResultAdapter],
    dict[str, VerificationResultAdapter],
    list[ChallengeRecord],
]:
    """Construct an immutable public snapshot of verified proposals, paths, and challenges."""
    proposals = {
        k: AgentProposal.model_validate(state["initial_proposals"][k])
        for k in sorted(state.get("initial_proposals", {}))
    }
    candidates = {
        k: PathResultAdapter.model_validate(state["candidates"][k])
        for k in sorted(state.get("candidates", {}))
    }
    evidence_catalog = {
        k: EvidenceRecord.model_validate(state["evidence"][k]).verification
        for k in sorted(state.get("evidence", {}))
    }
    challenges = [
        ChallengeRecord.model_validate(state["challenges"][k])
        for k in sorted(state.get("challenges", {}))
        if state["challenges"][k].get("status") != "rejected"
    ]
    return proposals, candidates, evidence_catalog, challenges


def build_agent_phase_request(
    *,
    config: DebateConfig,
    agent: AgentConfig,
    phase: DebatePhase,
    round_number: int,
    operation_id: str,
    budget: dict[str, Any] | ExecutionBudget,
    proposals_by_agent: dict[str, AgentProposal] | None = None,
    candidates_by_id: dict[str, PathResultAdapter] | None = None,
    evidence_catalog: dict[str, VerificationResultAdapter] | None = None,
    incoming_challenges: list[ChallengeRecord] | None = None,
) -> AgentPhaseRequest:
    """Build a canonical Member 1 AgentPhaseRequest enforcing proposal isolation when applicable."""
    budget_obj = (
        budget
        if isinstance(budget, ExecutionBudget)
        else ExecutionBudget.model_validate(budget)
    )
    if phase == DebatePhase.PROPOSAL:
        return AgentPhaseRequest(
            operation_id=operation_id,
            session_id=config.session_id,
            attempt=config.attempt,
            round_number=round_number,
            phase=phase,
            environment_revision=config.environment_summary.environment_revision,
            agent_config=agent,
            environment_summary=config.environment_summary,
            mission_constraints=config.mission_constraints,
            own_proposal=None,
            own_candidates=[],
            public_proposals=[],
            public_candidates=[],
            incoming_challenges=[],
            evidence_catalog={},
            budget=budget_obj,
            cancelled=False,
        )

    prop_map = proposals_by_agent or {}
    cand_map = candidates_by_id or {}
    own_cands = sorted(
        (c for c in cand_map.values() if c.agent_id == agent.agent_id),
        key=lambda c: (c.revision, c.candidate_id),
    )
    all_cands = sorted(
        cand_map.values(),
        key=lambda c: (c.agent_id, c.revision, c.candidate_id),
    )
    incoming_args = [
        ch.to_incoming_argument(config.session_id) for ch in (incoming_challenges or [])
    ]

    return AgentPhaseRequest(
        operation_id=operation_id,
        session_id=config.session_id,
        attempt=config.attempt,
        round_number=round_number,
        phase=phase,
        environment_revision=config.environment_summary.environment_revision,
        agent_config=agent,
        environment_summary=config.environment_summary,
        mission_constraints=config.mission_constraints,
        own_proposal=prop_map.get(agent.agent_id),
        own_candidates=own_cands,
        public_proposals=list(prop_map.values()),
        public_candidates=all_cands,
        incoming_challenges=incoming_args,
        evidence_catalog=dict(evidence_catalog or {}),
        budget=budget_obj,
        cancelled=False,
    )
