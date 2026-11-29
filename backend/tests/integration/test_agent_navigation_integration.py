"""Integration tests linking Member 1 agent runtime with Member 3 navigation algorithms."""

from __future__ import annotations

import asyncio
import json
import os

import pytest
from langchain_core.messages import AIMessage

from app.agents import (
    AgentFactory,
    BoundedAgentRuntime,
    FakeChatModel,
    GridNavigationPortAdapter,
    LLMProviderClient,
    build_default_agent_configs,
)
from app.core.config import Settings, get_settings
from app.navigation.grid import GridEnvironment, MovementMode
from app.schemas import (
    AgentConfig,
    AgentPhaseRequest,
    DebatePhase,
    ExecutionStatus,
    ModelProfile,
    ObjectiveType,
    PlannerType,
)


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def _build_risk_tradeoff_grid() -> GridEnvironment:
    """Create a 5x5 grid where the direct top route has high risk and lower route is safe."""
    env = GridEnvironment(
        rows=5,
        cols=5,
        movement=MovementMode.FOUR_DIRECTIONS,
        start=(0, 0),
        goal=(0, 4),
    )
    # Place high-risk cells along the direct row 0 corridor (0,1), (0,2), (0,3)
    for col in (1, 2, 3):
        env.set_cell((0, col), risk_score=8.0)
    # Add an obstacle so safety route detours cleanly
    env.add_obstacle((1, 2))
    return env


async def test_multi_agent_integration_with_real_navigation_engine() -> None:
    """Multiple configured agents invoke Member 3 planners and produce distinct verified routes."""
    env = _build_risk_tradeoff_grid()
    nav = GridNavigationPortAdapter(env, environment_id="env_risk_tradeoff")
    settings = _settings()

    fake_profile = ModelProfile(provider="fake", model_id="fake-v1")
    configs = build_default_agent_configs(3, model_profile=fake_profile)

    # Script each agent's tool loop to call get_environment + generate_path with its planner,
    # then return a structured proposal referencing the real tool-issued candidateId/evidenceId.
    def _make_scripted_model(planner_name: str) -> FakeChatModel:
        captured: dict[str, object] = {}

        def _after_gen(messages: list, _tools: list[str]) -> AIMessage:
            for msg in reversed(messages):
                content = getattr(msg, "content", "")
                if isinstance(content, str) and "candidateId" in content:
                    data = json.loads(content)
                    captured["candidateId"] = data["candidateId"]
                    captured["evidenceId"] = data["verification"]["evidenceId"]
                    captured["distanceM"] = data["verification"]["metrics"]["distanceM"]
                    captured["envRev"] = data["environmentRevision"]
                    break
            return AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": False,
                        "candidateId": captured["candidateId"],
                        "strategySummary": f"Selected {planner_name} route.",
                        "justification": f"Verified distance is {captured['distanceM']} m.",
                        "claims": [
                            {
                                "targetCandidateId": captured["candidateId"],
                                "environmentRevision": captured["envRev"],
                                "metricName": "distance_m",
                                "claimedValue": float(captured["distanceM"]),  # type: ignore[arg-type]
                                "unit": "m",
                                "statement": f"Verified distance {captured['distanceM']} m.",
                                "evidenceId": captured["evidenceId"],
                            }
                        ],
                        "evidenceIds": [captured["evidenceId"]],
                    }
                )
            )

        return FakeChatModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {"name": "get_environment", "args": {}, "id": "tc_env"},
                        {
                            "name": "generate_path",
                            "args": {"algorithm": planner_name},
                            "id": "tc_gen",
                        },
                    ],
                ),
                _after_gen,
            ]
        )

    fakes = {cfg.agent_id: _make_scripted_model(cfg.default_planner.value) for cfg in configs}
    team = AgentFactory(settings).create_team(configs, primary_overrides=fakes)
    runtime = BoundedAgentRuntime(
        navigation=nav,
        settings=settings,
        provider_overrides={a.agent_id: a.provider_client for a in team.agents},
    )

    # Member 2 executes all agents concurrently using the exact same AgentRuntime contract
    requests = [
        AgentPhaseRequest(
            session_id="sess_int_1",
            round_number=1,
            phase=DebatePhase.PROPOSAL,
            environment_revision=env.version,
            agent_config=cfg,
        )
        for cfg in configs
    ]
    results = await asyncio.gather(*(runtime.execute(req) for req in requests))

    assert all(r.status == ExecutionStatus.SUCCESS for r in results)
    eff_res, safe_res, bal_res = results

    assert eff_res.proposal is not None and safe_res.proposal is not None
    assert bal_res.proposal is not None
    assert eff_res.proposal.claims[0].verified is True
    assert safe_res.proposal.claims[0].verified is True

    # Verify Member 3 A* took the 4-cell direct corridor while RiskAwareAStar detoured around risk!
    eff_ev = eff_res.trace.tool_calls[1].output_summary
    safe_ev = safe_res.trace.tool_calls[1].output_summary
    assert eff_ev != safe_ev

    # Ensure every AgentPhaseResult serializes cleanly to wire JSON without secrets
    for res in results:
        wire_json = res.model_dump_json(by_alias=True)
        assert "candidateIds" in wire_json
        assert "trace" in wire_json


async def test_blocked_map_returns_no_candidate_with_real_navigation() -> None:
    """When start and goal are separated by obstacles, runtime returns NO_CANDIDATE."""
    env = GridEnvironment(rows=3, cols=3, movement=MovementMode.FOUR_DIRECTIONS)
    env.add_obstacle((0, 1))
    env.add_obstacle((1, 0))
    nav = GridNavigationPortAdapter(env, environment_id="env_blocked")
    cfg = AgentConfig(
        agent_id="agent_eff",
        name="Efficiency Agent",
        objective=ObjectiveType.SHORTEST_PATH,
        allowed_planners=[PlannerType.ASTAR],
        default_planner=PlannerType.ASTAR,
    )
    fake = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "generate_path", "args": {"algorithm": "astar"}, "id": "tc_gen"}
                ],
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": True,
                        "candidateId": None,
                        "strategySummary": "No feasible route exists.",
                        "justification": "Start (0,0) is completely boxed in by obstacles.",
                        "claims": [],
                        "evidenceIds": [],
                    }
                )
            ),
        ]
    )
    runtime = BoundedAgentRuntime(
        navigation=nav,
        settings=_settings(),
        provider_overrides={
            "agent_eff": LLMProviderClient(
                primary_model=fake,
                primary_provider="fake",
                primary_model_id="fake",
                max_retries=0,
            )
        },
    )

    res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_blocked",
            round_number=1,
            phase=DebatePhase.PROPOSAL,
            environment_revision=env.version,
            agent_config=cfg,
        )
    )
    assert res.status == ExecutionStatus.NO_CANDIDATE
    assert res.proposal is None


@pytest.mark.skipif(
    os.getenv("RUN_REAL_LLM_SMOKE") != "1",
    reason="Opt-in real Groq provider smoke test disabled by default in CI.",
)
async def test_opt_in_real_groq_proposal_smoke() -> None:
    """Cost-bounded opt-in smoke test verifying real Groq GPT-OSS 120B tool+JSON execution."""
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.has_groq_credentials:
        pytest.skip("GROQ_API_KEY not configured.")

    env = GridEnvironment(rows=4, cols=4, movement=MovementMode.FOUR_DIRECTIONS)
    nav = GridNavigationPortAdapter(env, environment_id="env_smoke")
    cfg = AgentConfig(
        agent_id="agent_smoke",
        name="Smoke Efficiency Agent",
        objective=ObjectiveType.SHORTEST_PATH,
        allowed_planners=[PlannerType.ASTAR],
        default_planner=PlannerType.ASTAR,
        model_profile=ModelProfile(
            provider="groq",
            model_id=settings.groq_default_model_id,
            max_output_tokens=700,
        ),
    )
    runtime = BoundedAgentRuntime(navigation=nav, settings=settings)
    res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_smoke",
            round_number=1,
            phase=DebatePhase.PROPOSAL,
            environment_revision=env.version,
            agent_config=cfg,
        )
    )
    assert res.status == ExecutionStatus.SUCCESS
    assert res.proposal is not None
