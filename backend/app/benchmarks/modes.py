"""Benchmark execution mode builders and frozen-proposal replay adapter."""

from __future__ import annotations

import copy

from app.orchestration.ports import AgentRuntime, NavigationPort, RecordingNavigationPort
from app.schemas.agent import AgentConfig
from app.schemas.benchmark import (
    BenchmarkBudgetPolicy,
    BenchmarkMode,
    BenchmarkScenario,
)
from app.schemas.common import DebatePhase, ExecutionStatus, ObjectiveType, PlannerType, new_id
from app.schemas.debate import AgentPhaseRequest, AgentPhaseResult
from app.schemas.judge import MissionPreset, build_scenario_anchors
from app.schemas.navigation import PathResultAdapter
from app.schemas.orchestration import DebateConfig, DebateResult, ExecutionBudgets, ExperimentMode
from app.schemas.trace import AgentExecutionTrace


def _default_single_agent(scenario: BenchmarkScenario) -> AgentConfig:
    """Build a strong mission-aligned single baseline agent from the scenario."""
    preset_to_obj = {
        MissionPreset.EMERGENCY: ObjectiveType.SAFETY,
        MissionPreset.INSPECTION: ObjectiveType.SAFETY,
        MissionPreset.WAREHOUSE: ObjectiveType.FASTEST_TRAVEL,
        MissionPreset.BALANCED: ObjectiveType.BALANCED,
        MissionPreset.CUSTOM: ObjectiveType.BALANCED,
    }
    base_profile = scenario.agents[0].model_profile.model_copy(deep=True)
    return AgentConfig(
        agent_id="baseline_single_agent",
        name="Baseline Mission Navigator",
        color="#0F766E",
        role_description=(
            f"Strong mission-aligned baseline navigator optimizing "
            f"for '{scenario.mission_constraints.mission_profile}'."
        ),
        objective=preset_to_obj.get(scenario.judge.preset, ObjectiveType.BALANCED),
        allowed_planners=[PlannerType.ASTAR, PlannerType.DIJKSTRA, PlannerType.WEIGHTED_ASTAR],
        default_planner=PlannerType.ASTAR,
        model_profile=base_profile,
    )


def build_mode_debate_config(
    scenario: BenchmarkScenario,
    mode: BenchmarkMode,
    *,
    session_id: str,
    seed: int | None,
    budget_policy: BenchmarkBudgetPolicy,
) -> DebateConfig:
    """Construct a comparable DebateConfig with identical scenario, constraints, and anchors."""
    anchors = (
        dict(scenario.judge.anchors)
        if scenario.judge.anchors
        else build_scenario_anchors(scenario.environment_summary, scenario.mission_constraints)
    )
    judge_cfg = scenario.judge.model_copy(update={"anchors": anchors}, deep=True)
    budgets: ExecutionBudgets = scenario.budgets.model_copy(deep=True)

    if mode == BenchmarkMode.MODE_A_SINGLE_AGENT:
        single_agent = (
            scenario.single_agent.model_copy(deep=True)
            if scenario.single_agent is not None
            else _default_single_agent(scenario)
        )
        if budget_policy == BenchmarkBudgetPolicy.MATCHED_BUDGET:
            non_judge_calls = max(1, budgets.max_total_model_calls - budgets.max_judge_calls)
            matched_budgets = budgets.model_copy(
                update={
                    "allow_single_agent_mode": True,
                    "max_agent_model_calls": non_judge_calls,
                    "max_agent_tool_calls": budgets.max_total_tool_calls,
                }
            )
        else:
            matched_budgets = budgets.model_copy(update={"allow_single_agent_mode": True})

        return DebateConfig(
            session_id=session_id,
            attempt=1,
            environment_summary=scenario.environment_summary.model_copy(deep=True),
            mission_constraints=scenario.mission_constraints.model_copy(deep=True),
            agents=[single_agent],
            judge=judge_cfg,
            budgets=matched_budgets,
            seed=seed,
            bypass_debate=True,
            experiment_mode=ExperimentMode.SINGLE_AGENT_BASELINE,
            metadata={"benchmarkScenarioId": scenario.scenario_id, "benchmarkMode": mode.value},
        )

    agents_copy = [a.model_copy(deep=True) for a in scenario.agents]
    if mode == BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE:
        return DebateConfig(
            session_id=session_id,
            attempt=1,
            environment_summary=scenario.environment_summary.model_copy(deep=True),
            mission_constraints=scenario.mission_constraints.model_copy(deep=True),
            agents=agents_copy,
            judge=judge_cfg,
            budgets=budgets,
            seed=seed,
            bypass_debate=True,
            experiment_mode=ExperimentMode.MULTI_AGENT_NO_DEBATE,
            metadata={"benchmarkScenarioId": scenario.scenario_id, "benchmarkMode": mode.value},
        )

    return DebateConfig(
        session_id=session_id,
        attempt=1,
        environment_summary=scenario.environment_summary.model_copy(deep=True),
        mission_constraints=scenario.mission_constraints.model_copy(deep=True),
        agents=agents_copy,
        judge=judge_cfg,
        budgets=budgets,
        seed=seed,
        bypass_debate=False,
        experiment_mode=ExperimentMode.COMPETITIVE_DEBATE,
        metadata={"benchmarkScenarioId": scenario.scenario_id, "benchmarkMode": mode.value},
    )


def extract_frozen_proposal_results(
    mode_b_result: DebateResult,
) -> tuple[dict[str, AgentPhaseResult], dict[str, PathResultAdapter]]:
    """Extract frozen Mode B initial proposals and verified PathResultAdapters for Mode C."""
    frozen_results: dict[str, AgentPhaseResult] = {}
    frozen_candidates: dict[str, PathResultAdapter] = {}

    for agent_id, proposal in mode_b_result.initial_proposals.items():
        cand = (
            mode_b_result.candidates.get(proposal.candidate_id) if proposal.candidate_id else None
        )
        ver = cand.verification if cand is not None else None
        if cand is not None:
            frozen_candidates[cand.candidate_id] = cand.model_copy(deep=True)

        reused_tools = [
            t.model_copy(update={"tool_call_id": new_id("tool_reused")})
            for t in mode_b_result.tool_records
            if t.phase == DebatePhase.PROPOSAL
            and (
                t.candidate_id == proposal.candidate_id
                or t.evidence_id in proposal.evidence_ids
            )
        ]
        ev_ids = [ver.evidence_id] if ver is not None else list(proposal.evidence_ids)
        cand_ids = [cand.candidate_id] if cand is not None else [proposal.candidate_id]

        trace = AgentExecutionTrace(
            operation_id="frozen_placeholder",
            session_id=mode_b_result.session_id,
            agent_id=agent_id,
            phase=DebatePhase.PROPOSAL,
            round_number=0,
            status=ExecutionStatus.SUCCESS,
            tool_calls=reused_tools,
            candidate_ids=cand_ids,
            evidence_ids=ev_ids,
            public_explanation=proposal.strategy_summary,
        )
        frozen_results[agent_id] = AgentPhaseResult(
            operation_id="frozen_placeholder",
            session_id=mode_b_result.session_id,
            agent_id=agent_id,
            phase=DebatePhase.PROPOSAL,
            round_number=0,
            status=ExecutionStatus.SUCCESS,
            proposal=proposal.model_copy(deep=True),
            candidate_ids=cand_ids,
            evidence_ids=ev_ids,
            public_explanation=proposal.strategy_summary,
            trace=trace,
        )
    return frozen_results, frozen_candidates


class FrozenProposalReplayRuntime:
    """
    Replays frozen Mode B initial proposals during Mode C's PROPOSAL phase while delegating
    all debate/refinement phases to the real injected AgentRuntime.
    """

    def __init__(
        self,
        delegate: AgentRuntime,
        frozen_proposals: dict[str, AgentPhaseResult],
        frozen_candidates: dict[str, PathResultAdapter] | None = None,
    ) -> None:
        self._delegate = delegate
        self._frozen = frozen_proposals
        self._frozen_candidates = frozen_candidates or {}

    @property
    def _navigation(self) -> NavigationPort | None:
        return getattr(self._delegate, "_navigation", None)

    @_navigation.setter
    def _navigation(self, value: NavigationPort | None) -> None:
        if hasattr(self._delegate, "_navigation"):
            self._delegate._navigation = value

    async def execute(self, request: AgentPhaseRequest) -> AgentPhaseResult:
        if request.phase == DebatePhase.PROPOSAL and request.agent_config.agent_id in self._frozen:
            cached = copy.deepcopy(self._frozen[request.agent_config.agent_id])
            for cid in cached.candidate_ids:
                cand = self._frozen_candidates.get(cid)
                nav = self._navigation
                if cand is not None and isinstance(nav, RecordingNavigationPort):
                    nav.record_external_candidate(cand.model_copy(deep=True))
            updated_trace = cached.trace.model_copy(
                update={
                    "operation_id": request.operation_id,
                    "session_id": request.session_id,
                }
            )
            updated_prop = (
                cached.proposal.model_copy(update={"session_id": request.session_id})
                if cached.proposal is not None
                else None
            )
            return cached.model_copy(
                update={
                    "operation_id": request.operation_id,
                    "session_id": request.session_id,
                    "proposal": updated_prop,
                    "trace": updated_trace,
                }
            )
        return await self._delegate.execute(request)
