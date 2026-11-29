"""Shared node helpers for event emission, cooperative control, and safe worker calls."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from app.orchestration.conditions import apply_human_interventions
from app.orchestration.events import EventEmitter
from app.orchestration.state import DebateGraphState, GraphRuntimeContext, parse_config
from app.schemas.agent import (
    AgentErrorInfo,
    AgentPhaseRequest,
    AgentPhaseResult,
    AgentProposal,
    Argument,
    ChallengeRecord,
    DebatePhase,
    PhaseOutcome,
    ResourceUsage,
)
from app.schemas.common import utc_now
from app.schemas.debate import AgentFailureRecord, ExecutionStatus, StopReason
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResult, VerificationResult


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
    phase: DebatePhase,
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
                "status": ExecutionStatus.CANCELLED.value,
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
                            "status": ExecutionStatus.CANCELLED.value,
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


async def invoke_agent_safely(
    request: AgentPhaseRequest,
    runtime: Runtime[GraphRuntimeContext],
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
        environment_revision=request.environment.revision,
    )

    if await deps.control.is_cancelled(request.session_id, request.attempt):
        return (
            AgentPhaseResult(
                operation_id=request.operation_id,
                agent_id=request.agent.agent_id,
                phase=request.phase,
                round=request.round,
                outcome=PhaseOutcome.CANCELLED,
                error=AgentErrorInfo(
                    code="CANCELLED_BEFORE_EXECUTION",
                    message="Execution cancelled prior to launching agent call.",
                    retryable=False,
                ),
            ),
            emitter.newly_emitted_ids,
            emitter.publish_failures,
            bool(emitter.publish_failures),
        )

    remaining_deadline_s = (request.deadline_at - utc_now()).total_seconds()
    if remaining_deadline_s <= 0.0:
        return (
            AgentPhaseResult(
                operation_id=request.operation_id,
                agent_id=request.agent.agent_id,
                phase=request.phase,
                round=request.round,
                outcome=PhaseOutcome.TIMEOUT,
                error=AgentErrorInfo(
                    code="DEADLINE_EXCEEDED",
                    message="Execution deadline expired prior to launching agent call.",
                    retryable=False,
                ),
            ),
            emitter.newly_emitted_ids,
            emitter.publish_failures,
            bool(emitter.publish_failures),
        )

    call_timeout = min(request.budget.timeout_s, remaining_deadline_s)
    async with deps.concurrency_semaphore:
        if await deps.control.is_cancelled(request.session_id, request.attempt):
            return (
                AgentPhaseResult(
                    operation_id=request.operation_id,
                    agent_id=request.agent.agent_id,
                    phase=request.phase,
                    round=request.round,
                    outcome=PhaseOutcome.CANCELLED,
                    error=AgentErrorInfo(
                        code="CANCELLED_IN_QUEUE",
                        message="Execution cancelled while waiting for concurrency slot.",
                        retryable=False,
                    ),
                ),
                emitter.newly_emitted_ids,
                emitter.publish_failures,
                bool(emitter.publish_failures),
            )

        await emitter.emit(
            event_type=DebateEventType.AGENT_STARTED.value,
            round_num=request.round,
            phase=request.phase,
            logical_key=f"agent_start_{request.operation_id}",
            agent_id=request.agent.agent_id,
            payload={
                "operationId": request.operation_id,
                "phase": request.phase.value,
                "round": request.round,
            },
        )

        try:
            result = await asyncio.wait_for(deps.runtime.execute(request), timeout=call_timeout)
            return (
                result,
                emitter.newly_emitted_ids,
                emitter.publish_failures,
                bool(emitter.publish_failures),
            )
        except TimeoutError:
            return (
                AgentPhaseResult(
                    operation_id=request.operation_id,
                    agent_id=request.agent.agent_id,
                    phase=request.phase,
                    round=request.round,
                    outcome=PhaseOutcome.TIMEOUT,
                    usage=ResourceUsage(model_calls=1, failed_model_calls=1),
                    error=AgentErrorInfo(
                        code="AGENT_TIMEOUT",
                        message=f"Agent invocation timed out after {call_timeout:.2f}s.",
                        retryable=True,
                    ),
                ),
                emitter.newly_emitted_ids,
                emitter.publish_failures,
                bool(emitter.publish_failures),
            )
        except Exception as exc:
            return (
                AgentPhaseResult(
                    operation_id=request.operation_id,
                    agent_id=request.agent.agent_id,
                    phase=request.phase,
                    round=request.round,
                    outcome=PhaseOutcome.PROVIDER_ERROR,
                    usage=ResourceUsage(model_calls=1, failed_model_calls=1),
                    error=AgentErrorInfo(
                        code="AGENT_RUNTIME_EXCEPTION",
                        message=f"Agent invocation raised {type(exc).__name__}: {exc}",
                        retryable=False,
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


def build_public_snapshot(
    state: DebateGraphState,
) -> tuple[
    list[AgentProposal],
    dict[str, PathResult],
    dict[str, VerificationResult],
    list[Argument],
    list[ChallengeRecord],
]:
    """Construct an immutable public snapshot of verified proposals, evidence, and messages."""
    proposals = [
        AgentProposal.model_validate(v)
        for k in sorted(state.get("initial_proposals", {}))
        for v in [state["initial_proposals"][k]]
    ]
    candidates = {k: PathResult.model_validate(v) for k, v in state.get("candidates", {}).items()}
    evidence = {
        k: EvidenceRecord.model_validate(v).verification
        for k, v in state.get("evidence", {}).items()
    }
    messages = [
        Argument.model_validate(m)
        for m in state.get("messages", [])
        if m.get("status") != "rejected"
    ]
    challenges = [
        ChallengeRecord.model_validate(c)
        for k in sorted(state.get("challenges", {}))
        for c in [state["challenges"][k]]
        if c.get("status") != "rejected"
    ]
    return proposals, candidates, evidence, messages, challenges
