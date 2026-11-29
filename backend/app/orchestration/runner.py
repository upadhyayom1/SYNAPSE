"""Public engine entry points: run_debate and checkpoint-backed resume_debate."""

from __future__ import annotations

import asyncio
import time
from datetime import timedelta
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from app.orchestration.graph import build_debate_graph
from app.orchestration.ports import (
    AgentRuntime,
    ControlPort,
    EventSink,
    InProcessControlPort,
    JudgeModelPort,
    NavigationPort,
    NoOpEventSink,
    RecordingNavigationPort,
)
from app.orchestration.state import (
    DebateGraphState,
    GraphRuntimeContext,
    build_initial_graph_state,
    to_debate_result,
)
from app.schemas.agent import SafeAgentError
from app.schemas.common import ExecutionStatus, new_id, utc_now
from app.schemas.orchestration import (
    AgentFailureRecord,
    DebateConfig,
    DebateResult,
    DebateStatus,
    OrchestrationPhase,
    StopReason,
)


def _default_thread_id(config: DebateConfig) -> str:
    return f"{config.session_id}:attempt:{config.attempt}"


def _compute_recursion_limit(config: DebateConfig) -> int:
    return max(60, (config.budgets.max_rounds + 2) * 20)


def _build_run_config(
    config: DebateConfig,
    *,
    thread_id: str,
    recursion_limit: int | None,
) -> dict[str, Any]:
    return {
        "configurable": {"thread_id": thread_id},
        "max_concurrency": config.budgets.max_concurrent_agents,
        "recursion_limit": recursion_limit or _compute_recursion_limit(config),
    }


def _handle_interrupted_result(
    raw_output: dict[str, Any],
    *,
    duration_ms: float,
    thread_id: str,
) -> DebateResult:
    paused_state: DebateGraphState = dict(raw_output)  # type: ignore[assignment]
    paused_state["status"] = DebateStatus.PAUSED.value
    paused_state["stop_reason"] = paused_state.get("stop_reason")
    result = to_debate_result(
        paused_state,
        duration_ms=duration_ms,
        checkpoint_thread_id=thread_id,
        resumable=True,
    )
    return result


async def _execute_graph(
    *,
    graph_input: Any,
    config: DebateConfig,
    runtime: AgentRuntime,
    event_sink: EventSink | None,
    control: ControlPort | None,
    judge_model: JudgeModelPort | None,
    checkpointer: BaseCheckpointSaver[Any] | None,
    thread_id: str | None,
    navigation_port: NavigationPort | None,
    recursion_limit: int | None,
    initial_fallback_state: DebateGraphState | None = None,
) -> DebateResult:
    sink = event_sink or NoOpEventSink()
    ctrl = control or InProcessControlPort()
    active_cp = checkpointer if checkpointer is not None else InMemorySaver()
    effective_thread = thread_id or _default_thread_id(config)
    graph = build_debate_graph(checkpointer=active_cp)

    # Automatically wrap Member 1's NavigationPort in a RecordingNavigationPort so
    # generated PathResultAdapter objects are captured without modifying Member 1 code.
    orig_runtime_nav = getattr(runtime, "_navigation", None)
    inner_nav = orig_runtime_nav or navigation_port
    if isinstance(inner_nav, RecordingNavigationPort):
        nav_recorder: RecordingNavigationPort | None = inner_nav
    elif inner_nav is not None:
        nav_recorder = RecordingNavigationPort(inner_nav)
    else:
        nav_recorder = None

    swapped_runtime_nav = False
    if (
        orig_runtime_nav is not None
        and nav_recorder is not None
        and orig_runtime_nav is not nav_recorder
    ):
        runtime._navigation = nav_recorder
        swapped_runtime_nav = True

    deadline_dt = utc_now() + timedelta(seconds=config.budgets.max_duration_s)
    deps = GraphRuntimeContext(
        runtime=runtime,
        event_sink=sink,
        control=ctrl,
        judge_model=judge_model,
        navigation_port=nav_recorder or navigation_port,
        navigation_recorder=nav_recorder,
        concurrency_semaphore=asyncio.Semaphore(config.budgets.max_concurrent_agents),
        deadline_dt=deadline_dt,
    )
    run_cfg = _build_run_config(
        config,
        thread_id=effective_thread,
        recursion_limit=recursion_limit,
    )

    started_perf = time.perf_counter()
    try:
        try:
            output = await graph.ainvoke(graph_input, run_cfg, context=deps)
        except GraphRecursionError as exc:
            elapsed_ms = (time.perf_counter() - started_perf) * 1000.0
            snapshot = await graph.aget_state(run_cfg)
            base_state: DebateGraphState = (
                dict(snapshot.values)  # type: ignore[assignment]
                if snapshot and snapshot.values
                else (
                    initial_fallback_state
                    or build_initial_graph_state(config, utc_now(), deadline_dt)
                )
            )
            phase_raw = str(base_state.get("phase", OrchestrationPhase.FINALIZE.value))
            phase_val = (
                OrchestrationPhase(phase_raw)
                if phase_raw in OrchestrationPhase._value2member_map_
                else OrchestrationPhase.FINALIZE
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=f"graph_{effective_thread}",
                agent_id="orchestrator",
                phase=phase_val,
                round_number=int(base_state.get("round", 0)),
                code="GRAPH_RECURSION_LIMIT",
                message=f"LangGraph recursion limit exceeded: {exc}",
                outcome=ExecutionStatus.BUDGET_EXHAUSTED,
            )
            base_state["status"] = DebateStatus.FAILED.value
            base_state["stop_reason"] = StopReason.FATAL_ERROR.value
            base_state["is_degraded"] = True
            base_state["degraded_reasons"] = list(base_state.get("degraded_reasons", [])) + [
                fail.message
            ]
            base_state["failures"] = list(base_state.get("failures", [])) + [
                fail.model_dump(mode="json")
            ]
            base_state["completed_at"] = utc_now().isoformat()
            return to_debate_result(
                base_state,
                duration_ms=elapsed_ms,
                checkpoint_thread_id=effective_thread,
                resumable=False,
            )
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - started_perf) * 1000.0
            snapshot_values = None
            try:
                snapshot = await graph.aget_state(run_cfg)
                snapshot_values = snapshot.values if snapshot else None
            except Exception:
                try:
                    async for hist in graph.aget_state_history(run_cfg):
                        if hist and hist.values:
                            snapshot_values = hist.values
                            break
                except Exception:
                    snapshot_values = None

            base_state = (
                dict(snapshot_values)  # type: ignore[assignment]
                if snapshot_values
                else (
                    initial_fallback_state
                    or build_initial_graph_state(config, utc_now(), deadline_dt)
                )
            )
            err = SafeAgentError(
                code="ORCHESTRATION_ERROR",
                message=f"Graph execution error ({type(exc).__name__}): {exc}",
                retryable=False,
            )
            phase_raw = str(base_state.get("phase", OrchestrationPhase.FINALIZE.value))
            phase_val = (
                OrchestrationPhase(phase_raw)
                if phase_raw in OrchestrationPhase._value2member_map_
                else OrchestrationPhase.FINALIZE
            )
            fail = AgentFailureRecord(
                failure_id=new_id("fail"),
                operation_id=f"graph_{effective_thread}",
                agent_id="orchestrator",
                phase=phase_val,
                round_number=int(base_state.get("round", 0)),
                code=err.code,
                message=err.message,
                outcome=ExecutionStatus.PROVIDER_ERROR,
            )
            base_state["status"] = DebateStatus.FAILED.value
            base_state["stop_reason"] = StopReason.FATAL_ERROR.value
            base_state["is_degraded"] = True
            base_state["degraded_reasons"] = list(base_state.get("degraded_reasons", [])) + [
                err.message
            ]
            base_state["failures"] = list(base_state.get("failures", [])) + [
                fail.model_dump(mode="json")
            ]
            base_state["completed_at"] = utc_now().isoformat()
            return to_debate_result(
                base_state,
                duration_ms=elapsed_ms,
                checkpoint_thread_id=effective_thread,
                resumable=False,
            )

        elapsed_ms = (time.perf_counter() - started_perf) * 1000.0
        if isinstance(output, dict) and "__interrupt__" in output:
            return _handle_interrupted_result(
                output,
                duration_ms=elapsed_ms,
                thread_id=effective_thread,
            )

        return to_debate_result(
            output,
            duration_ms=elapsed_ms,
            checkpoint_thread_id=effective_thread,
            resumable=False,
        )
    finally:
        if swapped_runtime_nav:
            runtime._navigation = orig_runtime_nav


async def run_debate(
    config: DebateConfig,
    runtime: AgentRuntime,
    event_sink: EventSink | None = None,
    control: ControlPort | None = None,
    *,
    judge_model: JudgeModelPort | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    thread_id: str | None = None,
    navigation_port: NavigationPort | None = None,
    recursion_limit: int | None = None,
) -> DebateResult:
    """
    Execute a full RoboDebate LangGraph workflow from frozen configuration to validated verdict.
    """
    started_at = utc_now()
    deadline_at = started_at + timedelta(seconds=config.budgets.max_duration_s)
    initial_state = build_initial_graph_state(config, started_at, deadline_at)

    return await _execute_graph(
        graph_input=initial_state,
        config=config,
        runtime=runtime,
        event_sink=event_sink,
        control=control,
        judge_model=judge_model,
        checkpointer=checkpointer,
        thread_id=thread_id,
        navigation_port=navigation_port,
        recursion_limit=recursion_limit,
        initial_fallback_state=initial_state,
    )


async def resume_debate(
    *,
    thread_id: str,
    checkpointer: BaseCheckpointSaver[Any],
    config: DebateConfig,
    runtime: AgentRuntime,
    event_sink: EventSink | None = None,
    control: ControlPort | None = None,
    judge_model: JudgeModelPort | None = None,
    navigation_port: NavigationPort | None = None,
    resume_value: Any = True,
    recursion_limit: int | None = None,
) -> DebateResult:
    """
    Resume a paused or checkpointed LangGraph debate without re-running completed phases.
    """
    graph = build_debate_graph(checkpointer=checkpointer)
    run_cfg = _build_run_config(
        config,
        thread_id=thread_id,
        recursion_limit=recursion_limit,
    )
    snapshot = await graph.aget_state(run_cfg)
    if snapshot is None or not snapshot.values:
        raise ValueError(f"No saved checkpoint state found for thread_id '{thread_id}'.")

    if getattr(snapshot, "interrupts", None):
        graph_input: Any = Command(resume=resume_value)
    else:
        graph_input = None

    return await _execute_graph(
        graph_input=graph_input,
        config=config,
        runtime=runtime,
        event_sink=event_sink,
        control=control,
        judge_model=judge_model,
        checkpointer=checkpointer,
        thread_id=thread_id,
        navigation_port=navigation_port,
        recursion_limit=recursion_limit,
        initial_fallback_state=dict(snapshot.values),  # type: ignore[arg-type]
    )
