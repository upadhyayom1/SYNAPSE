"""End-to-end integration tests uniting M1 (Agents), M2 (LangGraph), and M3 (Navigation)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from pydantic import Field, PrivateAttr

from app.agents import (
    AgentFactory,
    BoundedAgentRuntime,
    FakeChatModel,
    GridNavigationPortAdapter,
    build_default_agent_configs,
)
from app.benchmarks import run_benchmark
from app.core.config import Settings
from app.judge import LangChainJudgeModel
from app.navigation.grid import GridEnvironment
from app.navigation.grid import MovementMode as GridMovement
from app.orchestration import InProcessControlPort, run_debate
from app.schemas.agent import AgentConfig, ModelProfile
from app.schemas.benchmark import (
    BenchmarkBudgetPolicy,
    BenchmarkConfig,
    BenchmarkMode,
    BenchmarkScenario,
)
from app.schemas.common import DebatePhase, MovementMode, PlannerType
from app.schemas.events import DebateEventType
from app.schemas.judge import JudgeConfig, JudgeDecisionOutcome, JudgeWeights, MissionPreset
from app.schemas.navigation import MissionConstraints
from app.schemas.orchestration import DebateConfig, DebateResult, DebateStatus, ExecutionBudgets
from tests.fixtures.fake_runtime import FakeJudgeModel, RecordingEventSink


def _extract_untrusted_json(text: str, source: str) -> Any:
    pattern = rf'<untrusted_data source="{re.escape(source)}">\s*(.*?)\s*</untrusted_data>'
    match = re.search(pattern, text, re.DOTALL)
    if not match:
        return None
    raw = match.group(1).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _last_generated_tool_payload(messages: list[BaseMessage]) -> dict[str, Any] | None:
    for msg in reversed(messages):
        if isinstance(msg, ToolMessage):
            content = str(msg.content)
            if "candidateId" in content and "verification" in content:
                try:
                    data = json.loads(content)
                    if isinstance(data, dict) and "candidateId" in data:
                        return data
                except json.JSONDecodeError:
                    continue
    return None


class DynamicPhaseFakeChatModel(FakeChatModel):
    """
    Phase-aware deterministic FakeChatModel that collaborates with Member 1 BoundedAgentRuntime
    across PROPOSAL, ARGUMENT, CHALLENGE, REBUTTAL, and REFINEMENT phases using real M1 tools
    and Member 3 paths.
    """

    agent_config: AgentConfig
    challenge_target_for_refine: str | None = "agent_efficiency"
    concede_for_refinement_agent: str | None = "agent_efficiency"
    refinement_planner_map: dict[str, str] = Field(
        default_factory=lambda: {"agent_efficiency": PlannerType.RISK_ASTAR.value}
    )
    _challenge_issued: bool = PrivateAttr(default=False)

    def _next_item(self) -> Any:
        return self._handle_turn

    def _handle_turn(
        self,
        messages: list[BaseMessage],
        bound_tool_names: list[str],
    ) -> AIMessage:
        del bound_tool_names
        sys_text = str(messages[0].content) if messages else ""
        user_text = str(messages[1].content) if len(messages) > 1 else ""
        aid = self.agent_config.agent_id

        if "independent PROPOSAL phase" in sys_text:
            tool_data = _last_generated_tool_payload(messages)
            if tool_data is None:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "get_environment", "args": {}, "id": "tc_env"},
                        {"name": "get_constraints", "args": {}, "id": "tc_con"},
                        {
                            "name": "generate_path",
                            "args": {"algorithm": self.agent_config.default_planner.value},
                            "id": "tc_gen",
                        },
                    ],
                )
            cid = tool_data["candidateId"]
            ver = tool_data["verification"]
            ev_id = ver["evidenceId"]
            env_rev = tool_data["environmentRevision"]
            dist = float(ver["metrics"]["distanceM"])
            return AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": False,
                        "candidateId": cid,
                        "strategySummary": (
                            f"Selected {self.agent_config.default_planner.value} route "
                            f"for {self.agent_config.objective.value}."
                        ),
                        "justification": f"Verified distance is {dist:.2f}m ({ev_id}).",
                        "claims": [
                            {
                                "targetCandidateId": cid,
                                "environmentRevision": env_rev,
                                "metricName": "distance_m",
                                "claimedValue": dist,
                                "unit": "m",
                                "statement": f"Verified path distance is {dist:.2f} m.",
                                "evidenceId": ev_id,
                            }
                        ],
                        "evidenceIds": [ev_id],
                    }
                )
            )

        if "ARGUMENT phase" in sys_text:
            own_prop = _extract_untrusted_json(user_text, "own_proposal") or {}
            own_cands = _extract_untrusted_json(user_text, "own_candidates") or []
            cid = own_prop.get("candidateId") or (
                own_cands[0]["candidateId"] if own_cands else None
            )
            ev_ids = list(own_prop.get("evidenceIds") or [])
            if not ev_ids and own_cands:
                ver = own_cands[0].get("verification") or {}
                if "evidenceId" in ver:
                    ev_ids = [ver["evidenceId"]]
            env_rev = own_prop.get("environmentRevision", 1)
            claims = []
            if own_cands and own_cands[0].get("verification", {}).get("metrics") and ev_ids:
                dist = float(own_cands[0]["verification"]["metrics"]["distanceM"])
                claims.append(
                    {
                        "targetCandidateId": cid,
                        "environmentRevision": env_rev,
                        "metricName": "distance_m",
                        "claimedValue": dist,
                        "unit": "m",
                        "statement": f"Verified distance {dist:.2f}m.",
                        "evidenceId": ev_ids[0],
                    }
                )
            return AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "argument",
                        "targetCandidateId": cid,
                        "summary": (
                            f"{self.agent_config.name} supports {cid} with verified metrics."
                        ),
                        "claims": claims,
                        "evidenceIds": ev_ids,
                        "requestedAction": "none",
                    }
                )
            )

        if "CHALLENGE phase" in sys_text:
            competitors = _extract_untrusted_json(user_text, "public_proposals") or []
            target = None
            if self.challenge_target_for_refine and not self._challenge_issued:
                target = next(
                    (
                        c
                        for c in competitors
                        if c.get("agentId") == self.challenge_target_for_refine
                    ),
                    None,
                )
            if target is None and competitors and not self._challenge_issued:
                target = competitors[0]

            if target is not None and aid != "agent_efficiency":
                self._challenge_issued = True
                req_action = (
                    "request_refinement"
                    if target.get("agentId") == self.challenge_target_for_refine
                    else "request_rebuttal"
                )
                return AIMessage(
                    content=json.dumps(
                        {
                            "argumentType": "challenge",
                            "targetAgentId": target["agentId"],
                            "targetCandidateId": target["candidateId"],
                            "summary": (
                                f"Challenging {target['agentId']}'s route {target['candidateId']} "
                                "for risk and clearance trade-offs against alternatives."
                            ),
                            "claims": [],
                            "evidenceIds": list(target.get("evidenceIds") or []),
                            "requestedAction": req_action,
                        }
                    )
                )

            return AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "argument",
                        "summary": "No new challenge issued by this agent in this round.",
                        "claims": [],
                        "evidenceIds": [],
                        "requestedAction": "none",
                    }
                )
            )

        if "REBUTTAL phase" in sys_text:
            own_prop = _extract_untrusted_json(user_text, "own_proposal") or {}
            incoming = _extract_untrusted_json(user_text, "incoming_challenges") or []
            ch = incoming[0] if incoming else {}
            cid = own_prop.get("candidateId")
            ev_ids = list(own_prop.get("evidenceIds") or [])

            wants_refine = (
                aid == self.concede_for_refinement_agent
                and ch.get("requestedAction") == "request_refinement"
            )
            return AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "concession" if wants_refine else "rebuttal",
                        "targetAgentId": ch.get("speakerId"),
                        "targetCandidateId": cid,
                        "responseToMessageId": ch.get("messageId"),
                        "summary": (
                            f"Acknowledging risk concern on {cid}; requesting refinement."
                            if wants_refine
                            else f"Defending {cid} with verified evidence {ev_ids}."
                        ),
                        "claims": [],
                        "evidenceIds": ev_ids,
                        "requestedAction": "request_refinement" if wants_refine else "none",
                    }
                )
            )

        if "REFINEMENT phase" in sys_text:
            own_cands = _extract_untrusted_json(user_text, "own_candidates") or []
            parent_cid = own_cands[-1]["candidateId"] if own_cands else None
            tool_data = _last_generated_tool_payload(messages)
            if tool_data is None:
                alt_planner = self.refinement_planner_map.get(
                    aid, self.agent_config.default_planner.value
                )
                if alt_planner not in {p.value for p in self.agent_config.allowed_planners}:
                    alt_planner = self.agent_config.default_planner.value
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "generate_path",
                            "args": {"algorithm": alt_planner},
                            "id": "tc_ref_gen",
                        }
                    ],
                )
            new_cid = tool_data["candidateId"]
            new_ev = tool_data["verification"]["evidenceId"]
            return AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "refinement_note",
                        "targetCandidateId": new_cid,
                        "refinedCandidateId": new_cid,
                        "noImprovement": False,
                        "summary": (
                            f"Generated refined candidate {new_cid} linked to parent {parent_cid}."
                        ),
                        "claims": [],
                        "evidenceIds": [new_ev],
                        "requestedAction": "none",
                    }
                )
            )

        return AIMessage(
            content=json.dumps(
                {
                    "argumentType": "argument",
                    "summary": "Phase completed.",
                    "claims": [],
                    "evidenceIds": [],
                    "requestedAction": "none",
                }
            )
        )


def _build_tradeoff_environment() -> tuple[GridEnvironment, MissionConstraints]:
    env = GridEnvironment(
        rows=8,
        cols=8,
        movement=GridMovement.FOUR_DIRECTIONS,
        start=(0, 0),
        goal=(0, 7),
    )
    # Single central obstacle near row 0: A* hugs row 0 (min_clearance_m = 1.0, distance = 7m),
    # while RiskAwareA* avoids the risk halo around (1, 3) and routes with higher clearance.
    env.add_obstacle((1, 3))
    for r in range(3):
        for c in range(1, 7):
            if (r, c) != (1, 3):
                env.set_cell((r, c), risk_score=10.0)

    constraints = MissionConstraints(
        environment_revision=env.version,
        mission_profile="balanced",
        allowed_movement=MovementMode.FOUR,
        robot_radius_m=0.25,
        robot_speed_mps=1.5,
        turn_delay_s=0.5,
        min_clearance_m=0.0,
    )
    return env, constraints


def _build_m1_runtime(
    env: GridEnvironment,
    constraints: MissionConstraints,
    configs: list[AgentConfig],
    *,
    enable_refinement: bool = True,
) -> tuple[BoundedAgentRuntime, GridNavigationPortAdapter]:
    settings = Settings(_env_file=None)
    nav = GridNavigationPortAdapter(
        env,
        environment_id="env_m1_m2_m3",
        cell_size_m=1.0,
        constraints=constraints,
    )
    overrides: dict[str, FakeChatModel] = {
        cfg.agent_id: DynamicPhaseFakeChatModel(
            agent_config=cfg,
            challenge_target_for_refine="agent_efficiency" if enable_refinement else None,
            concede_for_refinement_agent="agent_efficiency" if enable_refinement else None,
        )
        for cfg in configs
    }
    team = AgentFactory(settings).create_team(configs, primary_overrides=overrides)
    runtime = BoundedAgentRuntime(
        navigation=nav,
        settings=settings,
        provider_overrides={a.agent_id: a.provider_client for a in team.agents},
    )
    return runtime, nav


async def test_full_m1_m2_m3_langgraph_debate_with_refinement_and_judge() -> None:
    """
    Full M1 (BoundedAgentRuntime) + M2 (LangGraph StateGraph + JudgeEvaluator) +
    M3 (GridEnvironment + A*/RiskAwareA*/Dijkstra) integration test.
    """
    env, constraints = _build_tradeoff_environment()
    model_profile = ModelProfile(provider="fake", model_id="fake-m1-m2-m3")
    configs = build_default_agent_configs(3, model_profile=model_profile)
    # Give agent_eff permission to try risk_astar during evidence-backed refinement
    configs[0] = configs[0].model_copy(
        update={
            "allowed_planners": [
                PlannerType.ASTAR,
                PlannerType.RISK_ASTAR,
                PlannerType.DIJKSTRA,
            ]
        }
    )

    runtime, nav = _build_m1_runtime(env, constraints, configs, enable_refinement=True)
    env_summary = await nav.get_environment_summary("sess_m123_full", env.version)

    debate_cfg = DebateConfig(
        session_id="sess_m123_full",
        attempt=1,
        environment_summary=env_summary,
        mission_constraints=constraints,
        agents=configs,
        judge=JudgeConfig.from_preset(MissionPreset.BALANCED, model_profile=model_profile),
        budgets=ExecutionBudgets(max_rounds=3, require_rebuttal_round=True),
    )

    sink = RecordingEventSink()
    control = InProcessControlPort()

    result = await run_debate(
        debate_cfg,
        runtime,
        sink,
        control,
        judge_model=FakeJudgeModel(),
    )

    assert result.status == DebateStatus.COMPLETED
    assert result.rebuttal_satisfied is True
    assert len(result.initial_proposals) == 3
    assert len(result.refined_candidates) >= 1
    assert result.refined_candidates[0].parent_candidate_id is not None
    assert result.refined_candidates[0].parent_candidate_id in result.candidates
    assert result.verdict is not None
    assert result.verdict.outcome == JudgeDecisionOutcome.SELECTED
    assert result.selected_candidate_id is not None

    # Verify M3 planners actually produced distinct geometric paths (short high-risk vs safe detour)
    unique_hashes = {c.path_hash for c in result.candidates.values() if c.path_hash}
    assert len(unique_hashes) >= 2

    # Ensure Proposal isolation was honored by M2 for M1
    prop_msgs_in_trace = [
        m for m in result.messages if m.argument.phase == DebatePhase.PROPOSAL
    ]
    assert prop_msgs_in_trace == []
    assert DebateEventType.PROPOSAL_REVISED.value in sink.event_types
    assert DebateEventType.JUDGE_VERDICT.value in sink.event_types

    # Full wire JSON round-trip check
    wire_json = json.dumps(result.model_dump(mode="json", by_alias=True))
    reloaded = DebateResult.model_validate(json.loads(wire_json))
    assert reloaded.selected_candidate_id == result.selected_candidate_id


async def test_m1_m2_m3_judge_priority_flip_with_real_routes() -> None:
    """Changing judge weights flips the winner between M3's A* shortcut and RiskAwareA* detour."""
    env, constraints = _build_tradeoff_environment()
    model_profile = ModelProfile(provider="fake", model_id="fake-m1-m2-m3")
    configs = build_default_agent_configs(2, model_profile=model_profile)

    # First run: strongly favor shortest distance -> picks A* along row 0 (distance 5m)
    rt1, nav1 = _build_m1_runtime(env, constraints, configs, enable_refinement=False)
    env_summary = await nav1.get_environment_summary("sess_flip_dist", env.version)
    cfg_dist = DebateConfig(
        session_id="sess_flip_dist",
        environment_summary=env_summary,
        mission_constraints=constraints,
        agents=configs,
        judge=JudgeConfig(
            preset=MissionPreset.CUSTOM,
            weights=JudgeWeights(
                distance_m=0.90,
                travel_time_s=0.05,
                turns=0.02,
                min_clearance_m=0.01,
                energy=0.01,
                compute_ms=0.01,
            ),
            model_profile=model_profile,
        ),
        budgets=ExecutionBudgets(max_rounds=2),
    )
    res_dist = await run_debate(
        cfg_dist, rt1, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )

    # Second run: favor clearance + fewer turns / inspection safety -> picks RiskAwareA* detour
    rt2, nav2 = _build_m1_runtime(env, constraints, configs, enable_refinement=False)
    cfg_safe = DebateConfig(
        session_id="sess_flip_safe",
        environment_summary=await nav2.get_environment_summary("sess_flip_safe", env.version),
        mission_constraints=constraints,
        agents=configs,
        judge=JudgeConfig(
            preset=MissionPreset.CUSTOM,
            weights=JudgeWeights(
                distance_m=0.02,
                travel_time_s=0.03,
                turns=0.05,
                min_clearance_m=0.88,
                energy=0.01,
                compute_ms=0.01,
            ),
            model_profile=model_profile,
        ),
        budgets=ExecutionBudgets(max_rounds=2),
    )
    res_safe = await run_debate(
        cfg_safe, rt2, RecordingEventSink(), InProcessControlPort(), judge_model=FakeJudgeModel()
    )

    assert res_dist.selected_candidate_id is not None
    assert res_safe.selected_candidate_id is not None
    cand_dist = res_dist.candidates[res_dist.selected_candidate_id]
    cand_safe = res_safe.candidates[res_safe.selected_candidate_id]
    assert cand_dist.agent_id == "agent_efficiency"
    assert cand_safe.agent_id == "agent_safety"
    assert cand_dist.verification is not None and cand_dist.verification.metrics is not None
    assert cand_safe.verification is not None and cand_safe.verification.metrics is not None
    assert cand_dist.verification.metrics.distance_m <= cand_safe.verification.metrics.distance_m
    assert (
        cand_safe.verification.metrics.min_clearance_m
        >= cand_dist.verification.metrics.min_clearance_m
    )


async def test_m1_m2_m3_three_arm_benchmark_with_langchain_judge() -> None:
    """Run Mode A/B/C benchmark with real M1 runtime + M3 planner + LangChainJudge."""
    env, constraints = _build_tradeoff_environment()
    model_profile = ModelProfile(provider="fake", model_id="fake-m1-m2-m3")
    configs = build_default_agent_configs(2, model_profile=model_profile)

    rt, nav = _build_m1_runtime(env, constraints, configs, enable_refinement=False)
    env_summary = await nav.get_environment_summary("bench_m123", env.version)

    # Dynamic LangChain BaseChatModel adapter for the Judge
    class _DynamicJudgeChat(GenericFakeChatModel):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            user_msg = str(messages[-1].content)
            marker = "JudgeRawDecision:\n\n"
            raw_part = user_msg.split(marker, 1)[1]
            packet = json.loads(raw_part)
            top = packet["eligibleRankedCandidates"][0]
            payload = json.dumps(
                {
                    "selectedCandidateId": top["candidateId"],
                    "rationale": f"Verified top ranked candidate {top['candidateId']}.",
                    "constraintSatisfactionSummary": "All constraints verified by M3.",
                    "keyTradeOffs": ["Verified real M3 trade-off evaluation."],
                    "rejectedAlternatives": [],
                    "citedEvidenceIds": [top["evidenceId"]],
                    "citedClaims": [],
                    "debateInfluencedOutcome": False,
                    "debateInfluenceSummary": "Confirmed verified ranking.",
                }
            )
            from langchain_core.outputs import ChatGeneration, ChatResult

            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content=payload,
                            usage_metadata={
                                "input_tokens": 90,
                                "output_tokens": 40,
                                "total_tokens": 130,
                            },
                        )
                    )
                ]
            )

    bcfg = BenchmarkConfig(
        benchmark_id="bench_m123",
        name="Real M1+M2+M3 Benchmark",
        scenarios=[
            BenchmarkScenario(
                scenario_id="risk_corridor",
                name="Risk vs Shortest Corridor",
                environment_summary=env_summary,
                mission_constraints=constraints,
                agents=configs,
                single_agent=configs[0].model_copy(deep=True),
                judge=JudgeConfig.from_preset(
                    MissionPreset.BALANCED, model_profile=model_profile
                ),
                budgets=ExecutionBudgets(max_rounds=2),
                seeds=[1],
            )
        ],
        modes=[
            BenchmarkMode.MODE_A_SINGLE_AGENT,
            BenchmarkMode.MODE_B_MULTI_AGENT_NO_DEBATE,
            BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE,
        ],
        budget_policy=BenchmarkBudgetPolicy.MATCHED_BUDGET,
        reuse_frozen_initial_proposals=True,
        is_synthetic_fixture=True,
    )

    bres = await run_benchmark(
        bcfg,
        rt,
        judge_model=LangChainJudgeModel(_DynamicJudgeChat(messages=iter([]))),
        navigation_port=nav,
    )

    assert len(bres.runs) == 3
    assert all(r.status == DebateStatus.COMPLETED for r in bres.runs)
    assert all(r.valid_candidate_found for r in bres.runs)
    assert bres.aggregates_by_mode[BenchmarkMode.MODE_C_MULTI_AGENT_DEBATE].successful_runs == 1


def test_cli_real_m1_m3_mode(tmp_path: Path) -> None:
    """Verify standalone CLI runs cleanly in --real-m1-m3 mode without web/DB services."""
    out_file = tmp_path / "real_m123_out.json"
    backend_dir = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [
            sys.executable,
            "scripts/run_debate_demo.py",
            "--real-m1-m3",
            "--agents",
            "3",
            "--output-json",
            str(out_file),
        ],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "[REAL M1+M3 INTEGRATION MODE" in proc.stdout
    assert out_file.exists()
    reloaded = DebateResult.model_validate_json(out_file.read_text(encoding="utf-8"))
    assert reloaded.status == DebateStatus.COMPLETED
    assert reloaded.verdict is not None
    assert reloaded.selected_candidate_id is not None
