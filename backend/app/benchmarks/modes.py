"""Benchmark execution mode builders and frozen-proposal replay adapter."""

from __future__ import annotations

import copy

from app.orchestration.ports import AgentRuntime
from app.schemas.agent import (
    AgentConfig,
    AgentPhaseRequest,
    AgentPhaseResult,
    DebatePhase,
    PhaseOutcome,
)
from app.schemas.benchmark import (
    BenchmarkBudgetPolicy,
    BenchmarkMode,
    BenchmarkScenario,
)
from app.schemas.common import new_id
from app.schemas.debate import DebateConfig, DebateResult, ExecutionBudgets, ExperimentMode
from app.schemas.judge import MissionPreset, build_scenario_anchors
from app.schemas.navigation import ObjectiveType, PlannerType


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
            f"for '{scenario.mission.purpose}'."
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
        else build_scenario_anchors(scenario.environment, scenario.robot, scenario.mission)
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
            environment=scenario.environment.model_copy(deep=True),
            robot=scenario.robot.model_copy(deep=True),
            mission=scenario.mission.model_copy(deep=True),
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
            environment=scenario.environment.model_copy(deep=True),
            robot=scenario.robot.model_copy(deep=True),
            mission=scenario.mission.model_copy(deep=True),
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
        environment=scenario.environment.model_copy(deep=True),
        robot=scenario.robot.model_copy(deep=True),
        mission=scenario.mission.model_copy(deep=True),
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
) -> dict[str, AgentPhaseResult]:
    """Extract initial proposal phase outputs per agent_id from Mode B for paired Mode C reuse."""
    frozen: dict[str, AgentPhaseResult] = {}
    for agent_id, proposal in mode_b_result.initial_proposals.items():
        cand = (
            mode_b_result.candidates.get(proposal.candidate_id) if proposal.candidate_id else None
        )
        ver = cand.verification if cand is not None else None
        agent_tools = [
            t.model_copy(deep=True)
            for t in mode_b_result.tool_records
            if t.agent_id == agent_id and t.phase == DebatePhase.PROPOSAL
        ]
        # Preserve identical metrics, path, and verification evidence while updating operation_id.
        frozen[agent_id] = AgentPhaseResult(
            operation_id="frozen_placeholder",
            agent_id=agent_id,
            phase=DebatePhase.PROPOSAL,
            round=0,
            outcome=PhaseOutcome.SUCCESS,
            proposal=proposal.model_copy(deep=True),
            new_candidates=[cand.model_copy(deep=True)] if cand is not None else [],
            new_evidence=[ver.model_copy(deep=True)] if ver is not None else [],
            tool_records=[
                t.model_copy(update={"tool_call_id": new_id("tool_reused")}) for t in agent_tools
            ],
        )
    return frozen


class FrozenProposalReplayRuntime:
    """
    Replays frozen Mode B initial proposals during Mode C's PROPOSAL phase while delegating
    all debate/refinement phases to the real injected AgentRuntime.
    """

    def __init__(
        self,
        delegate: AgentRuntime,
        frozen_proposals: dict[str, AgentPhaseResult],
    ) -> None:
        self._delegate = delegate
        self._frozen = frozen_proposals

    async def execute(self, request: AgentPhaseRequest) -> AgentPhaseResult:
        if request.phase == DebatePhase.PROPOSAL and request.agent.agent_id in self._frozen:
            cached = copy.deepcopy(self._frozen[request.agent.agent_id])
            return cached.model_copy(update={"operation_id": request.operation_id})
        return await self._delegate.execute(request)
