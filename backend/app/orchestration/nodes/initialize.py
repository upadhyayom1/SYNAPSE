"""Initialization node: validates DebateConfig, freezes revision, and allocates ledger."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from app.orchestration.nodes.common import (
    build_emitter,
    check_boundary_control,
    emitter_state_patch,
)
from app.orchestration.state import DebateGraphState, GraphRuntimeContext, parse_config
from app.orchestration.validation import validate_debate_config_runtime
from app.schemas.common import ExecutionStatus, new_id
from app.schemas.events import DebateEventType
from app.schemas.orchestration import (
    AgentFailureRecord,
    DebateStatus,
    OrchestrationPhase,
    StopReason,
)


async def initialize_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Validate frozen mission, agent configs, judge criteria, and execution budgets."""
    config = parse_config(state)
    emitter = build_emitter(state, runtime)

    errors, warnings = validate_debate_config_runtime(config)
    if errors:
        err_msg = "; ".join(errors)
        fail = AgentFailureRecord(
            failure_id=new_id("fail"),
            operation_id=f"init_{config.session_id}_{config.attempt}",
            agent_id="orchestrator",
            phase=OrchestrationPhase.INITIALIZE,
            round_number=0,
            code="INVALID_CONFIGURATION",
            message=err_msg,
            outcome=ExecutionStatus.INVALID_OUTPUT,
        )
        await emitter.emit(
            event_type=DebateEventType.EXECUTION_FAILED.value,
            round_num=0,
            phase=OrchestrationPhase.INITIALIZE,
            logical_key="init_invalid_config",
            payload={"code": "INVALID_CONFIGURATION", "errors": errors},
        )
        patch: dict[str, Any] = {
            "phase": OrchestrationPhase.INITIALIZE.value,
            "status": DebateStatus.FAILED.value,
            "stop_reason": StopReason.FATAL_ERROR.value,
            "failures": [fail.model_dump(mode="json")],
            "degraded_reasons": [err_msg],
        }
        patch.update(emitter_state_patch(emitter))
        return patch

    await emitter.emit(
        event_type=DebateEventType.DEBATE_INITIALIZED.value,
        round_num=0,
        phase=OrchestrationPhase.INITIALIZE,
        logical_key="debate_initialized",
        payload={
            "experimentMode": config.experiment_mode.value,
            "environmentId": config.environment_summary.environment_id,
            "environmentRevision": config.environment_summary.environment_revision,
            "agentCount": len(config.agents),
            "maxRounds": config.budgets.max_rounds,
            "warnings": warnings,
        },
    )

    abort, ctrl_patch = await check_boundary_control(
        state,
        runtime,
        phase=OrchestrationPhase.INITIALIZE,
    )
    if abort:
        if warnings:
            ctrl_patch["notes"] = warnings
        return ctrl_patch

    await emitter.emit(
        event_type=DebateEventType.DEBATE_STARTED.value,
        round_num=0,
        phase=OrchestrationPhase.INITIALIZE,
        logical_key="debate_started",
        payload={
            "sessionId": config.session_id,
            "attempt": config.attempt,
            "status": DebateStatus.RUNNING.value,
            "experimentMode": config.experiment_mode.value,
        },
    )

    patch = {
        "phase": OrchestrationPhase.PROPOSAL.value,
        "status": DebateStatus.RUNNING.value,
        "notes": warnings,
    }
    patch.update(ctrl_patch)
    patch["phase"] = OrchestrationPhase.PROPOSAL.value
    patch["status"] = DebateStatus.RUNNING.value
    patch.update(emitter_state_patch(emitter))
    return patch
