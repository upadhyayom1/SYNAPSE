"""Unit tests for Stage 4 objective registry and dynamic agent factory."""

from __future__ import annotations

import math

import pytest

from app.agents.factory import AgentFactory, build_default_agent_configs
from app.agents.objectives import (
    get_objective_spec,
    is_planner_supported_by_navigation,
    list_objectives,
    validate_objective_params,
)
from app.agents.provider import FakeChatModel
from app.core.config import Settings
from app.schemas.agent import AgentConfig, ModelProfile
from app.schemas.common import ObjectiveType, PlannerType


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def test_objective_registry_covers_all_objectives_and_planners_sync_with_m3() -> None:
    """All ObjectiveType entries exist in registry and align with M3's algorithm registry."""
    specs = list_objectives()
    assert set(specs.keys()) == set(ObjectiveType)
    for planner in PlannerType:
        assert is_planner_supported_by_navigation(planner) is True

    safety = get_objective_spec(ObjectiveType.SAFETY)
    assert PlannerType.RISK_ASTAR in safety.recommended_planners


def test_validate_objective_params_rejects_invalid_and_negative_values() -> None:
    """Parameter validation rejects unknown keys, negative values, non-finite, and zero custom."""
    merged = validate_objective_params(ObjectiveType.SAFETY, {"risk_weight": 3.5})
    assert merged["risk_weight"] == 3.5
    assert merged["clearance_weight"] == 1.0

    with pytest.raises(ValueError, match="not supported"):
        validate_objective_params(ObjectiveType.SHORTEST_PATH, {"risk_weight": 1.0})

    with pytest.raises(ValueError, match="non-negative"):
        validate_objective_params(ObjectiveType.SAFETY, {"risk_weight": -0.5})

    with pytest.raises(ValueError, match="finite"):
        validate_objective_params(ObjectiveType.SAFETY, {"risk_weight": math.inf})

    with pytest.raises(ValueError, match="heuristic_weight"):
        validate_objective_params(ObjectiveType.SHORTEST_PATH, {"heuristic_weight": 0.5})

    with pytest.raises(ValueError, match="positive weight"):
        validate_objective_params(
            ObjectiveType.CUSTOM,
            {
                "distance_weight": 0.0,
                "terrain_weight": 0.0,
                "risk_weight": 0.0,
                "energy_weight": 0.0,
            },
        )


def test_factory_creates_team_within_bounds_and_warns_on_duplicate_objectives() -> None:
    """Factory creates 2-8 agents, rejects invalid counts/IDs, and warns on duplicate roles."""
    factory = AgentFactory(_settings(min_agents=2, max_agents=8))
    fake_profile = ModelProfile(provider="fake", model_id="fake-v1")

    configs_3 = build_default_agent_configs(3, model_profile=fake_profile)
    team = factory.create_team(
        configs_3,
        primary_overrides={c.agent_id: FakeChatModel() for c in configs_3},
    )
    assert len(team.agents) == 3
    assert team.warnings == []
    assert team.get("agent_safety").objective == ObjectiveType.SAFETY

    configs_8 = build_default_agent_configs(8, model_profile=fake_profile)
    team_8 = factory.create_team(configs_8)
    assert len(team_8.agents) == 8

    # Duplicate objective allowed with explicit diversity warning
    dup_obj_configs = [
        AgentConfig(
            agent_id="a1",
            name="Agent 1",
            objective=ObjectiveType.SHORTEST_PATH,
            model_profile=fake_profile,
        ),
        AgentConfig(
            agent_id="a2",
            name="Agent 2",
            objective=ObjectiveType.SHORTEST_PATH,
            model_profile=fake_profile,
        ),
    ]
    dup_team = factory.create_team(dup_obj_configs)
    assert len(dup_team.warnings) == 1
    assert "Duplicate objective" in dup_team.warnings[0]

    # Too few / too many rejected
    with pytest.raises(ValueError, match="outside allowed range"):
        factory.create_team([configs_3[0]])

    # Duplicate agent_id rejected
    with pytest.raises(ValueError, match="Duplicate agent_id"):
        factory.create_team([configs_3[0], configs_3[0]])
