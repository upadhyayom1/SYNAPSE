"""Serializable LangGraph state schema, dependency context, and projections."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any, TypedDict

from app.orchestration.ports import (
    AgentRuntime,
    ControlPort,
    EventSink,
    JudgeModelPort,
    NavigationPort,
    RecordingNavigationPort,
)
from app.orchestration.reducers import (
    make_unique_list_reducer,
    merge_append_messages,
    merge_challenges,
    merge_immutable_dict,
    merge_interventions,
    merge_rounds,
    merge_staged_results,
    merge_string_set,
)
from app.schemas.agent import AgentConfig
from app.schemas.common import utc_now
from app.schemas.debate import AgentProposal, RoundRequest
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import JudgeVerdict
from app.schemas.navigation import PathResultAdapter
from app.schemas.orchestration import (
    AgentFailureRecord,
    BudgetLedger,
    ChallengeRecord,
    DebateConfig,
    DebateResult,
    DebateRound,
    DebateState,
    DebateStatus,
    ExperimentMode,
    HumanInterventionRecord,
    OrchestrationPhase,
    RecordedArgument,
    RefinementRequest,
    StopReason,
)
from app.schemas.trace import ToolCallRecord


class DebateGraphState(TypedDict):
    """Serializable LangGraph state holding all canonical debate artifacts."""

    session_id: str
    attempt: int
    environment_revision: int
    config: dict[str, Any]
    agent_order: list[str]
    phase: str
    round: int
    status: str
    stop_reason: str | None
    started_at: str
    deadline_at: str
    completed_at: str | None

    # Canonical stores with parallel-safe idempotent reducers
    initial_proposals: Annotated[dict[str, dict[str, Any]], merge_immutable_dict]
    candidates: Annotated[dict[str, dict[str, Any]], merge_immutable_dict]
    evidence: Annotated[dict[str, dict[str, Any]], merge_immutable_dict]
    messages: Annotated[list[dict[str, Any]], merge_append_messages]
    challenges: Annotated[dict[str, dict[str, Any]], merge_challenges]
    round_requests: Annotated[list[dict[str, Any]], make_unique_list_reducer("request_id")]
    refinement_requests: Annotated[list[dict[str, Any]], make_unique_list_reducer("request_id")]
    tool_records: Annotated[list[dict[str, Any]], make_unique_list_reducer("tool_call_id")]
    rounds: Annotated[list[dict[str, Any]], merge_rounds]
    failures: Annotated[list[dict[str, Any]], make_unique_list_reducer("failure_id")]
    interventions: Annotated[list[dict[str, Any]], merge_interventions]

    # Staging buffer for parallel Send workers before deterministic barrier merge
    staged_phase_results: Annotated[dict[str, dict[str, Any]], merge_staged_results]

    # Sequential coordinator/barrier state
    budget_ledger: dict[str, Any]
    emitted_event_ids: Annotated[list[str], merge_string_set]
    degraded_reasons: Annotated[list[str], merge_string_set]
    notes: Annotated[list[str], merge_string_set]
    rebuttal_satisfied: bool
    is_degraded: bool
    event_delivery_degraded: bool
    identical_path_groups: list[list[str]]
    active_round_started_at: str | None
    last_best_score: float | None
    prev_best_score: float | None
    attempted_refinement_signatures: Annotated[list[str], merge_string_set]
    pending_refinement_targets: dict[str, dict[str, Any]]
    pending_rebuttal_assignments: dict[str, list[dict[str, Any]]]
    comparative_critique_mode: bool
    evaluation_summary: dict[str, Any] | None
    verdict: dict[str, Any] | None


@dataclass(slots=True)
class GraphRuntimeContext:
    """Non-serializable runtime dependencies injected via LangGraph Runtime context."""

    runtime: AgentRuntime
    event_sink: EventSink
    control: ControlPort
    judge_model: JudgeModelPort | None = None
    navigation_port: NavigationPort | None = None
    navigation_recorder: RecordingNavigationPort | None = None
    concurrency_semaphore: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(4))
    deadline_dt: datetime = field(default_factory=utc_now)


def parse_config(state: DebateGraphState) -> DebateConfig:
    """Deserialize frozen DebateConfig from graph state."""
    return DebateConfig.model_validate(state["config"])


def parse_ledger(state: DebateGraphState) -> BudgetLedger:
    """Deserialize BudgetLedger from graph state."""
    return BudgetLedger.model_validate(state["budget_ledger"])


def parse_agents(state: DebateGraphState) -> list[AgentConfig]:
    """Return configured agents in canonical configuration order."""
    config = parse_config(state)
    return config.agents


def build_initial_graph_state(
    config: DebateConfig, started_at: datetime, deadline_at: datetime
) -> DebateGraphState:
    """Construct the initial serializable LangGraph state prior to initialization validation."""
    return {
        "session_id": config.session_id,
        "attempt": config.attempt,
        "environment_revision": config.environment_summary.environment_revision,
        "config": config.model_dump(mode="json"),
        "agent_order": [a.agent_id for a in config.agents],
        "phase": OrchestrationPhase.INITIALIZE.value,
        "round": 0,
        "status": DebateStatus.INITIALIZED.value,
        "stop_reason": None,
        "started_at": started_at.isoformat(),
        "deadline_at": deadline_at.isoformat(),
        "completed_at": None,
        "initial_proposals": {},
        "candidates": {},
        "evidence": {},
        "messages": [],
        "challenges": {},
        "round_requests": [],
        "refinement_requests": [],
        "tool_records": [],
        "rounds": [],
        "failures": [],
        "interventions": [],
        "staged_phase_results": {},
        "budget_ledger": BudgetLedger().model_dump(mode="json"),
        "emitted_event_ids": [],
        "degraded_reasons": [],
        "notes": [],
        "rebuttal_satisfied": False,
        "is_degraded": False,
        "event_delivery_degraded": False,
        "identical_path_groups": [],
        "active_round_started_at": None,
        "last_best_score": None,
        "prev_best_score": None,
        "attempted_refinement_signatures": [],
        "pending_refinement_targets": {},
        "pending_rebuttal_assignments": {},
        "comparative_critique_mode": False,
        "evaluation_summary": None,
        "verdict": None,
    }


def to_debate_state(state: DebateGraphState) -> DebateState:
    """Project raw serializable graph state into a strongly typed DebateState model."""
    config = parse_config(state)
    return DebateState(
        session_id=state["session_id"],
        attempt=state["attempt"],
        environment_revision=state["environment_revision"],
        config=config,
        phase=OrchestrationPhase(state["phase"]),
        round_number=state["round"],
        status=DebateStatus(state["status"]),
        stop_reason=StopReason(state["stop_reason"]) if state.get("stop_reason") else None,
        initial_proposals={
            k: AgentProposal.model_validate(v)
            for k, v in state.get("initial_proposals", {}).items()
        },
        candidates={
            k: PathResultAdapter.model_validate(v)
            for k, v in state.get("candidates", {}).items()
        },
        evidence={
            k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
        },
        messages=[RecordedArgument.model_validate(m) for m in state.get("messages", [])],
        challenges={
            k: ChallengeRecord.model_validate(v) for k, v in state.get("challenges", {}).items()
        },
        round_requests=[RoundRequest.model_validate(r) for r in state.get("round_requests", [])],
        refinement_requests=[
            RefinementRequest.model_validate(r) for r in state.get("refinement_requests", [])
        ],
        tool_records=[ToolCallRecord.model_validate(t) for t in state.get("tool_records", [])],
        rounds=[DebateRound.model_validate(r) for r in state.get("rounds", [])],
        budget_ledger=parse_ledger(state),
        failures=[AgentFailureRecord.model_validate(f) for f in state.get("failures", [])],
        interventions=[
            HumanInterventionRecord.model_validate(i) for i in state.get("interventions", [])
        ],
        rebuttal_satisfied=bool(state.get("rebuttal_satisfied", False)),
        is_degraded=bool(state.get("is_degraded", False)),
        degraded_reasons=list(state.get("degraded_reasons", [])),
        verdict=(JudgeVerdict.model_validate(state["verdict"]) if state.get("verdict") else None),
        started_at=datetime.fromisoformat(state["started_at"]),
        deadline_at=datetime.fromisoformat(state["deadline_at"]),
        completed_at=(
            datetime.fromisoformat(state["completed_at"]) if state.get("completed_at") else None
        ),
    )


def to_debate_result(
    state: DebateGraphState,
    *,
    duration_ms: float,
    checkpoint_thread_id: str | None = None,
    resumable: bool = False,
) -> DebateResult:
    """Convert final graph state into the complete public DebateResult contract."""
    typed_state = to_debate_state(state)
    config = typed_state.config
    candidates = typed_state.candidates
    refined = [c for c in candidates.values() if c.parent_candidate_id is not None]
    verdict = typed_state.verdict
    selected_id = verdict.selected_candidate_id if verdict is not None else None

    completed_at = typed_state.completed_at or utc_now()
    stop_reason = typed_state.stop_reason or StopReason.FATAL_ERROR

    return DebateResult(
        session_id=typed_state.session_id,
        attempt=typed_state.attempt,
        environment_revision=typed_state.environment_revision,
        experiment_mode=config.experiment_mode,
        is_baseline=config.experiment_mode != ExperimentMode.COMPETITIVE_DEBATE,
        config=config,
        status=typed_state.status,
        stop_reason=stop_reason,
        is_degraded=typed_state.is_degraded,
        degraded_reasons=typed_state.degraded_reasons,
        rebuttal_satisfied=typed_state.rebuttal_satisfied,
        initial_proposals=typed_state.initial_proposals,
        refined_candidates=refined,
        candidates=candidates,
        evidence=typed_state.evidence,
        messages=typed_state.messages,
        challenges=list(typed_state.challenges.values()),
        rounds=typed_state.rounds,
        verdict=verdict,
        selected_candidate_id=selected_id,
        budget_ledger=typed_state.budget_ledger,
        failures=typed_state.failures,
        interventions=typed_state.interventions,
        tool_records=typed_state.tool_records,
        duration_ms=max(0.0, duration_ms),
        started_at=typed_state.started_at,
        completed_at=completed_at,
        checkpoint_thread_id=checkpoint_thread_id,
        resumable=resumable,
        event_delivery_degraded=bool(state.get("event_delivery_degraded", False)),
        notes=list(state.get("notes", [])),
    )
