"""Dynamic configurable agent factory supporting 2-8 competing agents."""

from __future__ import annotations

from dataclasses import dataclass, field

from langchain_core.language_models.chat_models import BaseChatModel

from app.agents.objectives import (
    ObjectiveSpec,
    get_objective_spec,
    is_planner_supported_by_navigation,
    validate_objective_params,
)
from app.agents.provider import LLMProviderClient, LLMProviderFactory
from app.core.config import Settings
from app.schemas.agent import AgentConfig, ModelProfile
from app.schemas.common import ObjectiveType, PlannerType


@dataclass(frozen=True, slots=True)
class ConfiguredAgent:
    """Instantiated reusable competing agent bound to validated objective and LLM client."""

    config: AgentConfig
    objective_spec: ObjectiveSpec
    validated_objective_params: dict[str, float]
    provider_client: LLMProviderClient

    @property
    def agent_id(self) -> str:
        """Return stable unique agent ID."""
        return self.config.agent_id

    @property
    def name(self) -> str:
        """Return display name."""
        return self.config.name

    @property
    def objective(self) -> ObjectiveType:
        """Return configured optimization objective."""
        return self.config.objective


@dataclass(frozen=True, slots=True)
class AgentTeamBuildResult:
    """Validated set of competing agents plus non-fatal diversity warnings."""

    agents: list[ConfiguredAgent]
    warnings: list[str] = field(default_factory=list)

    def get(self, agent_id: str) -> ConfiguredAgent:
        """Look up a configured agent by ID."""
        for agent in self.agents:
            if agent.agent_id == agent_id:
                return agent
        raise KeyError(f"Unknown agent_id '{agent_id}'.")


class AgentFactory:
    """Create validated single agents and multi-agent teams without duplicated role classes."""

    def __init__(
        self,
        settings: Settings,
        provider_factory: LLMProviderFactory | None = None,
    ) -> None:
        self._settings = settings
        self._provider_factory = provider_factory or LLMProviderFactory(settings)

    def create_agent(
        self,
        config: AgentConfig,
        *,
        primary_override: BaseChatModel | None = None,
        fallback_override: BaseChatModel | None = None,
        base_backoff_s: float = 0.25,
    ) -> ConfiguredAgent:
        """Validate configuration and instantiate one reusable ConfiguredAgent."""
        spec = get_objective_spec(config.objective)
        validated_params = validate_objective_params(config.objective, config.objective_params)

        for planner in config.allowed_planners:
            if not is_planner_supported_by_navigation(planner):
                raise ValueError(
                    f"Planner '{planner.value}' is not registered in navigation engine."
                )

        provider_client = self._provider_factory.build_client(
            config.model_profile,
            primary_override=primary_override,
            fallback_override=fallback_override,
            base_backoff_s=base_backoff_s,
        )

        return ConfiguredAgent(
            config=config,
            objective_spec=spec,
            validated_objective_params=validated_params,
            provider_client=provider_client,
        )

    def create_team(
        self,
        configs: list[AgentConfig],
        *,
        primary_overrides: dict[str, BaseChatModel] | None = None,
        fallback_overrides: dict[str, BaseChatModel] | None = None,
        base_backoff_s: float = 0.25,
    ) -> AgentTeamBuildResult:
        """Validate agent count bounds, uniqueness, diversity, and build 2-8 agents."""
        min_count = self._settings.min_agents
        max_count = self._settings.max_agents
        if not (min_count <= len(configs) <= max_count):
            raise ValueError(
                f"Agent count {len(configs)} outside allowed range [{min_count}, {max_count}]."
            )

        seen_ids: set[str] = set()
        seen_objectives: set[ObjectiveType] = set()
        warnings: list[str] = []
        agents: list[ConfiguredAgent] = []

        prim_map = primary_overrides or {}
        fb_map = fallback_overrides or {}

        for cfg in configs:
            if cfg.agent_id in seen_ids:
                raise ValueError(f"Duplicate agent_id '{cfg.agent_id}' is not allowed.")
            seen_ids.add(cfg.agent_id)

            if cfg.objective in seen_objectives:
                warnings.append(
                    f"Duplicate objective '{cfg.objective.value}' on agent '{cfg.agent_id}'; "
                    "diversity of objectives may be reduced."
                )
            seen_objectives.add(cfg.objective)

            agents.append(
                self.create_agent(
                    cfg,
                    primary_override=prim_map.get(cfg.agent_id),
                    fallback_override=fb_map.get(cfg.agent_id),
                    base_backoff_s=base_backoff_s,
                )
            )

        return AgentTeamBuildResult(agents=agents, warnings=warnings)


_DEFAULT_TEMPLATES: list[tuple[str, str, str, ObjectiveType, PlannerType, list[PlannerType]]] = [
    (
        "agent_efficiency",
        "Efficiency Agent",
        "#06b6d4",
        ObjectiveType.SHORTEST_PATH,
        PlannerType.ASTAR,
        [PlannerType.ASTAR, PlannerType.DIJKSTRA, PlannerType.WEIGHTED_ASTAR],
    ),
    (
        "agent_safety",
        "Safety Agent",
        "#10b981",
        ObjectiveType.SAFETY,
        PlannerType.RISK_ASTAR,
        [PlannerType.RISK_ASTAR, PlannerType.MULTIOBJ_ASTAR, PlannerType.DIJKSTRA],
    ),
    (
        "agent_balanced",
        "Balanced Strategist",
        "#f59e0b",
        ObjectiveType.BALANCED,
        PlannerType.MULTIOBJ_ASTAR,
        [PlannerType.MULTIOBJ_ASTAR, PlannerType.ASTAR, PlannerType.DIJKSTRA],
    ),
    (
        "agent_energy",
        "Energy Optimizer",
        "#8b5cf6",
        ObjectiveType.ENERGY_EFFICIENCY,
        PlannerType.MULTIOBJ_ASTAR,
        [PlannerType.MULTIOBJ_ASTAR, PlannerType.DIJKSTRA, PlannerType.ASTAR],
    ),
    (
        "agent_smooth",
        "Least-Turns Pilot",
        "#ec4899",
        ObjectiveType.LEAST_TURNS,
        PlannerType.ASTAR,
        [PlannerType.ASTAR, PlannerType.DIJKSTRA],
    ),
    (
        "agent_fastest",
        "Speed Navigator",
        "#ef4444",
        ObjectiveType.FASTEST_TRAVEL,
        PlannerType.ASTAR,
        [PlannerType.ASTAR, PlannerType.DIJKSTRA, PlannerType.WEIGHTED_ASTAR],
    ),
    (
        "agent_compute",
        "Compute-Lean Planner",
        "#14b8a6",
        ObjectiveType.COMPUTATIONAL_EFFICIENCY,
        PlannerType.WEIGHTED_ASTAR,
        [PlannerType.WEIGHTED_ASTAR, PlannerType.ASTAR, PlannerType.BFS],
    ),
    (
        "agent_custom",
        "Custom Specialist",
        "#64748b",
        ObjectiveType.CUSTOM,
        PlannerType.MULTIOBJ_ASTAR,
        [PlannerType.MULTIOBJ_ASTAR, PlannerType.RISK_ASTAR, PlannerType.ASTAR],
    ),
]


def build_default_agent_configs(
    count: int = 3,
    *,
    model_profile: ModelProfile | None = None,
) -> list[AgentConfig]:
    """Generate 2-8 distinct default AgentConfig instances for presets or tests."""
    if not (2 <= count <= 8):
        raise ValueError("Default agent count must be between 2 and 8.")
    profile = model_profile or ModelProfile()
    configs: list[AgentConfig] = []
    for agent_id, name, color, objective, default_planner, allowed in _DEFAULT_TEMPLATES[:count]:
        configs.append(
            AgentConfig(
                agent_id=agent_id,
                name=name,
                color=color,
                objective=objective,
                default_planner=default_planner,
                allowed_planners=allowed,
                model_profile=profile.model_copy(),
            )
        )
    return configs
