"""Unit tests for Stage 2 canonical Pydantic schemas, LLM settings, and port protocols."""

from __future__ import annotations

import math

import pytest
from pydantic import SecretStr, ValidationError

from app.agents.ports import AgentRuntime, NavigationPort
from app.core.config import Settings
from app.schemas import (
    AgentConfig,
    AgentExecutionTrace,
    AgentPhaseRequest,
    AgentPhaseResult,
    AgentProposal,
    Argument,
    ArgumentType,
    Claim,
    DebatePhase,
    EnvironmentSummary,
    EvaluatePathRequest,
    ExecutionBudget,
    ExecutionStatus,
    GeneratePathRequest,
    GridPoint,
    MissionConstraints,
    ModelProfile,
    MovementMode,
    ObjectiveType,
    PathResultAdapter,
    PathSearchStatus,
    PlannerType,
    RequestedAction,
    SafeAgentError,
    UsageMetrics,
    VerificationResultAdapter,
    VerifiedMetrics,
)


def test_settings_llm_defaults_and_empty_secrets_normalized() -> None:
    """Empty secret strings in .env must normalize to None without breaking Settings."""
    settings = Settings(
        _env_file=None,  # type: ignore[arg-type]
        groq_api_key=SecretStr("   "),
        gemini_api_key="",  # type: ignore[arg-type]
        llm_fallback_provider="",  # type: ignore[arg-type]
        llm_fallback_model_id="  ",
    )

    assert settings.groq_api_key is None
    assert settings.gemini_api_key is None
    assert settings.has_groq_credentials is False
    assert settings.has_gemini_credentials is False
    assert settings.llm_fallback_provider is None
    assert settings.llm_fallback_model_id is None
    assert settings.llm_primary_provider == "groq"
    assert settings.llm_primary_model_id == "openai/gpt-oss-120b"
    assert settings.has_ollama_configured is True


def test_robo_base_model_camelcase_wire_roundtrip() -> None:
    """Schemas accept snake_case in Python and serialize/parse camelCase on wire JSON."""
    config = AgentConfig(
        agent_id="agent_eff",
        name="Efficiency Agent",
        color="#10b981",
        objective=ObjectiveType.SHORTEST_PATH,
        allowed_planners=[PlannerType.ASTAR, PlannerType.DIJKSTRA],
        default_planner=PlannerType.ASTAR,
        model_profile=ModelProfile(provider="fake", model_id="fake-model"),
    )

    wire = config.model_dump(by_alias=True)
    assert wire["agentId"] == "agent_eff"
    assert wire["defaultPlanner"] == "astar"
    assert wire["modelProfile"]["modelId"] == "fake-model"

    reloaded = AgentConfig.model_validate(wire)
    assert reloaded == config


def test_agent_config_rejects_disallowed_default_planner_and_extra_fields() -> None:
    """AgentConfig enforces planner membership and forbids unknown fields."""
    with pytest.raises(ValidationError, match="default_planner"):
        AgentConfig(
            agent_id="agent_safe",
            name="Safety Agent",
            objective=ObjectiveType.SAFETY,
            allowed_planners=[PlannerType.RISK_ASTAR],
            default_planner=PlannerType.ASTAR,
        )

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        AgentConfig(
            agent_id="agent_safe",
            name="Safety Agent",
            objective=ObjectiveType.SAFETY,
            unknown_field="bad",  # type: ignore[call-arg]
        )


def test_finite_float_validation_rejects_nan_and_inf() -> None:
    """Finite float validators must reject NaN and infinite metric/claim values."""
    with pytest.raises(ValidationError, match="finite"):
        VerifiedMetrics(
            distance_m=math.nan,
            turns=1,
            travel_time_s=5.0,
            energy=2.0,
            min_clearance_m=1.0,
            objective_cost=5.0,
            nodes_expanded=10,
            compute_ms=1.2,
        )

    with pytest.raises(ValidationError, match="finite"):
        Claim(
            target_candidate_id="cand_1",
            environment_revision=1,
            metric_name="distance_m",
            claimed_value=math.inf,
            unit="m",
            statement="Infinite distance",
            evidence_id="ev_1",
        )


def test_phase_request_result_and_ports_protocol_conformance() -> None:
    """Verify full AgentPhaseRequest -> AgentPhaseResult cycle and runtime_checkable Ports."""
    config = AgentConfig(
        agent_id="agent_1",
        name="Shortest Path Agent",
        objective=ObjectiveType.SHORTEST_PATH,
    )
    metrics = VerifiedMetrics(
        distance_m=12.0,
        turns=2,
        travel_time_s=12.5,
        energy=14.0,
        min_clearance_m=1.0,
        objective_cost=12.0,
        nodes_expanded=25,
        compute_ms=0.8,
    )
    verification = VerificationResultAdapter(
        evidence_id="ev_1",
        valid=True,
        environment_revision=1,
        metrics=metrics,
    )
    candidate = PathResultAdapter(
        candidate_id="cand_1",
        agent_id="agent_1",
        revision=1,
        environment_revision=1,
        algorithm=PlannerType.ASTAR,
        objective=ObjectiveType.SHORTEST_PATH,
        status=PathSearchStatus.FOUND,
        path=[GridPoint(row=0, col=0), GridPoint(row=0, col=1)],
        path_hash="hash_1",
        verification=verification,
    )
    request = AgentPhaseRequest(
        session_id="sess_1",
        round_number=1,
        phase=DebatePhase.PROPOSAL,
        environment_revision=1,
        agent_config=config,
        environment_summary=EnvironmentSummary(
            environment_id="env_1",
            environment_revision=1,
            rows=10,
            cols=10,
            movement_mode=MovementMode.FOUR,
            start=GridPoint(row=0, col=0),
            goal=GridPoint(row=9, col=9),
            obstacle_count=5,
            obstacle_density=0.05,
        ),
        mission_constraints=MissionConstraints(environment_revision=1),
        own_candidates=[candidate],
        evidence_catalog={"ev_1": verification},
        budget=ExecutionBudget(max_model_calls=4, max_tool_calls=6),
    )

    proposal = AgentProposal(
        session_id="sess_1",
        agent_id="agent_1",
        agent_name="Shortest Path Agent",
        objective=ObjectiveType.SHORTEST_PATH,
        candidate_id="cand_1",
        environment_revision=1,
        algorithm=PlannerType.ASTAR,
        strategy_summary="Minimize geometric distance using A*.",
        justification="Verified distance is 12.0 m.",
        claims=[
            Claim(
                target_candidate_id="cand_1",
                environment_revision=1,
                metric_name="distance_m",
                claimed_value=12.0,
                unit="m",
                statement="Path distance is 12.0 m.",
                evidence_id="ev_1",
                verified=True,
            )
        ],
        evidence_ids=["ev_1"],
    )
    argument = Argument(
        session_id="sess_1",
        round_number=1,
        phase=DebatePhase.ARGUMENT,
        speaker_id="agent_1",
        speaker_name="Shortest Path Agent",
        argument_type=ArgumentType.ARGUMENT,
        target_candidate_id="cand_1",
        summary="Candidate cand_1 achieves 12.0 m.",
        evidence_ids=["ev_1"],
        requested_action=RequestedAction.NONE,
    )
    trace = AgentExecutionTrace(
        operation_id=request.operation_id,
        session_id="sess_1",
        agent_id="agent_1",
        phase=DebatePhase.PROPOSAL,
        round_number=1,
        status=ExecutionStatus.SUCCESS,
        candidate_ids=["cand_1"],
        evidence_ids=["ev_1"],
        public_explanation="Submitted verified shortest-path proposal.",
        usage=UsageMetrics(model_calls=1, tool_calls=2),
    )
    result = AgentPhaseResult(
        operation_id=request.operation_id,
        session_id="sess_1",
        agent_id="agent_1",
        phase=DebatePhase.PROPOSAL,
        round_number=1,
        status=ExecutionStatus.SUCCESS,
        proposal=proposal,
        argument=argument,
        candidate_ids=["cand_1"],
        evidence_ids=["ev_1"],
        public_explanation="Submitted verified shortest-path proposal.",
        trace=trace,
        usage=trace.usage,
        error=SafeAgentError(code="NONE", message="ok", retryable=False),
    )

    assert result.model_dump(by_alias=True)["status"] == "success"

    class DummyNav:
        async def get_environment_summary(
            self, session_id: str, environment_revision: int
        ) -> EnvironmentSummary:
            raise NotImplementedError

        async def get_mission_constraints(
            self, session_id: str, environment_revision: int
        ) -> MissionConstraints:
            raise NotImplementedError

        async def generate(self, request: GeneratePathRequest) -> PathResultAdapter:
            raise NotImplementedError

        async def evaluate(self, request: EvaluatePathRequest) -> VerificationResultAdapter:
            raise NotImplementedError

    class DummyRuntime:
        async def execute(self, request: AgentPhaseRequest) -> AgentPhaseResult:
            raise NotImplementedError

    assert isinstance(DummyNav(), NavigationPort)
    assert isinstance(DummyRuntime(), AgentRuntime)
