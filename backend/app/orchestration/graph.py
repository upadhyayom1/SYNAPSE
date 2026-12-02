"""Compiled LangGraph StateGraph wiring dynamic parallel fan-out, barriers, and adaptive rounds."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from app.orchestration.nodes import (
    argument_barrier_node,
    argument_dispatch_node,
    argument_worker_node,
    challenge_barrier_node,
    challenge_dispatch_node,
    challenge_worker_node,
    decide_round_node,
    degraded_insufficient_node,
    evaluation_node,
    fan_out_arguments,
    fan_out_challenges,
    fan_out_proposals,
    fan_out_rebuttals,
    fan_out_refinements,
    finalize_node,
    initialize_node,
    judge_node,
    proposal_barrier_node,
    proposal_dispatch_node,
    proposal_worker_node,
    rebuttal_barrier_node,
    rebuttal_dispatch_node,
    rebuttal_worker_node,
    refinement_barrier_node,
    refinement_dispatch_node,
    refinement_worker_node,
    round_start_node,
    route_after_evaluation,
    route_after_proposal_barrier,
    route_after_round_decision,
)
from app.orchestration.state import DebateGraphState, GraphRuntimeContext
from app.schemas.orchestration import StopReason


def _route_after_initialize(state: DebateGraphState) -> str:
    if state.get("stop_reason") is not None:
        return "finalize"
    return "proposal_dispatch"


def _route_after_round_start(state: DebateGraphState) -> str:
    stop_reason = state.get("stop_reason")
    if stop_reason == StopReason.CANCELLED.value:
        return "finalize"
    if stop_reason is not None:
        return "evaluation"
    return "argument_dispatch"


def _route_after_rebuttal_barrier(state: DebateGraphState) -> str:
    stop_reason = state.get("stop_reason")
    if stop_reason == StopReason.CANCELLED.value:
        return "finalize"
    if stop_reason == StopReason.REBUTTAL_FAILED.value:
        return "evaluation"
    return "refinement_dispatch"


def build_debate_graph(
    *,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> Any:
    """Build and compile the complete RoboDebate LangGraph workflow."""
    builder = StateGraph(DebateGraphState, context_schema=GraphRuntimeContext)

    builder.add_node("initialize", initialize_node)
    builder.add_node("proposal_dispatch", proposal_dispatch_node)
    builder.add_node("proposal_worker", proposal_worker_node)
    builder.add_node("proposal_barrier", proposal_barrier_node)
    builder.add_node("degraded_insufficient", degraded_insufficient_node)

    builder.add_node("round_start", round_start_node)
    builder.add_node("argument_dispatch", argument_dispatch_node)
    builder.add_node("argument_worker", argument_worker_node)
    builder.add_node("argument_barrier", argument_barrier_node)

    builder.add_node("challenge_dispatch", challenge_dispatch_node)
    builder.add_node("challenge_worker", challenge_worker_node)
    builder.add_node("challenge_barrier", challenge_barrier_node)

    builder.add_node("rebuttal_dispatch", rebuttal_dispatch_node)
    builder.add_node("rebuttal_worker", rebuttal_worker_node)
    builder.add_node("rebuttal_barrier", rebuttal_barrier_node)

    builder.add_node("refinement_dispatch", refinement_dispatch_node)
    builder.add_node("refinement_worker", refinement_worker_node)
    builder.add_node("refinement_barrier", refinement_barrier_node)

    builder.add_node("decide_round", decide_round_node)
    builder.add_node("evaluation", evaluation_node)
    builder.add_node("judge", judge_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "initialize")
    builder.add_conditional_edges(
        "initialize",
        _route_after_initialize,
        {"proposal_dispatch": "proposal_dispatch", "finalize": "finalize"},
    )

    builder.add_conditional_edges(
        "proposal_dispatch",
        fan_out_proposals,
        ["proposal_worker", "finalize"],
    )
    builder.add_edge("proposal_worker", "proposal_barrier")
    builder.add_conditional_edges(
        "proposal_barrier",
        route_after_proposal_barrier,
        {
            "degraded_insufficient": "degraded_insufficient",
            "evaluation": "evaluation",
            "round_start": "round_start",
        },
    )
    builder.add_edge("degraded_insufficient", "finalize")

    builder.add_conditional_edges(
        "round_start",
        _route_after_round_start,
        {
            "argument_dispatch": "argument_dispatch",
            "evaluation": "evaluation",
            "finalize": "finalize",
        },
    )

    builder.add_conditional_edges(
        "argument_dispatch",
        fan_out_arguments,
        ["argument_worker", "evaluation", "finalize"],
    )
    builder.add_edge("argument_worker", "argument_barrier")
    builder.add_edge("argument_barrier", "challenge_dispatch")

    builder.add_conditional_edges(
        "challenge_dispatch",
        fan_out_challenges,
        ["challenge_worker", "evaluation", "finalize"],
    )
    builder.add_edge("challenge_worker", "challenge_barrier")
    builder.add_edge("challenge_barrier", "rebuttal_dispatch")

    builder.add_conditional_edges(
        "rebuttal_dispatch",
        fan_out_rebuttals,
        ["rebuttal_worker", "rebuttal_barrier", "evaluation", "finalize"],
    )
    builder.add_edge("rebuttal_worker", "rebuttal_barrier")
    builder.add_conditional_edges(
        "rebuttal_barrier",
        _route_after_rebuttal_barrier,
        {
            "refinement_dispatch": "refinement_dispatch",
            "evaluation": "evaluation",
            "finalize": "finalize",
        },
    )

    builder.add_conditional_edges(
        "refinement_dispatch",
        fan_out_refinements,
        ["refinement_worker", "decide_round", "finalize"],
    )
    builder.add_edge("refinement_worker", "refinement_barrier")
    builder.add_edge("refinement_barrier", "decide_round")

    builder.add_conditional_edges(
        "decide_round",
        route_after_round_decision,
        {
            "round_start": "round_start",
            "evaluation": "evaluation",
            "finalize": "finalize",
        },
    )

    builder.add_conditional_edges(
        "evaluation",
        route_after_evaluation,
        {"judge": "judge", "finalize": "finalize"},
    )
    builder.add_edge("judge", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)
