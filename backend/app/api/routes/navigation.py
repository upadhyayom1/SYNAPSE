"""Published scenarios, capabilities and bounded deterministic navigation endpoints."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from app.agents.objectives import is_planner_supported_by_navigation, list_objectives
from app.api.dependencies import Cache, Config, Mongo, rate_limit
from app.api.errors import ApiError
from app.auth.accounts import Owner
from app.persistence.live import LiveStore
from app.repositories.platform import missing
from app.schemas.common import GridPoint, ObjectiveType, PlannerType, RoboBaseModel
from app.schemas.judge import JudgeWeights, MissionPreset
from app.schemas.navigation import (
    EnvironmentSummary,
    EvaluatePathRequest,
    GeneratePathRequest,
    MissionConstraints,
    PathResultAdapter,
    VerificationResultAdapter,
)
from app.services.runs import EnvironmentInput, resolve_environment
from app.workers.engine import configured_models, probe_ollama_models, ready_provider

router = APIRouter(tags=["Navigation"])


class Scenario(RoboBaseModel):
    id: str
    name: str
    description: str
    environment: EnvironmentInput


def scenario(sid, name, description, grid):
    return Scenario(
        id=sid,
        name=name,
        description=description,
        environment=EnvironmentInput(grid=grid, mission=MissionConstraints(environment_revision=1)),
    )


SCENARIOS = {
    item.id: item
    for item in [
        scenario(
            "warehouse",
            "Warehouse aisle",
            "An aisle blocked across its center.",
            {
                "rows": 7,
                "cols": 9,
                "start": {"row": 3, "col": 0},
                "goal": {"row": 3, "col": 8},
                "cells": [
                    {"point": {"row": row, "col": 4}, "blocked": True} for row in range(2, 5)
                ],
            },
        ),
        scenario(
            "terrain",
            "Uneven terrain",
            "A direct route crosses higher-cost terrain.",
            {
                "rows": 7,
                "cols": 9,
                "start": {"row": 3, "col": 0},
                "goal": {"row": 3, "col": 8},
                "cells": [
                    {"point": {"row": 3, "col": col}, "terrainCost": 3, "energyCost": 2}
                    for col in range(2, 7)
                ],
            },
        ),
        scenario(
            "blocked",
            "Sealed passage",
            "A wall spans the grid and separates the endpoints.",
            {
                "rows": 5,
                "cols": 5,
                "start": {"row": 2, "col": 0},
                "goal": {"row": 2, "col": 4},
                "cells": [{"point": {"row": row, "col": 2}, "blocked": True} for row in range(5)],
            },
        ),
    ]
}


class ModelCapability(RoboBaseModel):
    provider: str
    model_id: str
    configured: bool


class Capabilities(RoboBaseModel):
    schema_version: int = 1
    models: list[ModelCapability]
    objectives: list[ObjectiveType]
    planners: list[PlannerType]
    workers: dict[Literal["debate", "benchmark"], bool]
    max_agents: int
    max_rounds: int
    max_active_debates: int
    max_active_benchmarks: int
    max_grid_dimension: int = 60
    features: list[str]
    judge_presets: dict[MissionPreset, JudgeWeights] = Field(default_factory=dict)
    navigation_features: list[str] = Field(default_factory=list)
    min_agents: int = 2


@router.get("/capabilities")
async def capabilities(owner: Owner, cache: Cache, settings: Config) -> Capabilities:
    store = LiveStore(cache, settings)
    kinds = ("debate", "benchmark")
    health = await cache.mget(*(store.health(kind) for kind in kinds))
    ollama_online, ollama_tags = await probe_ollama_models(settings)

    catalog: list[tuple[str, str, bool]] = []
    seen: set[tuple[str, str]] = set()

    def _add(provider: str, model_id: str, configured: bool) -> None:
        key = (provider, model_id)
        if provider == "fake" or key in seen:
            return
        seen.add(key)
        catalog.append((provider, model_id, configured))

    def _is_ready(provider: str, model_id: str) -> bool:
        if provider == "ollama":
            return ollama_online and (not ollama_tags or model_id in ollama_tags)
        return ready_provider(settings, provider)

    primary = (settings.llm_primary_provider, settings.llm_primary_model_id)
    _add(primary[0], primary[1], _is_ready(primary[0], primary[1]))
    if settings.llm_fallback_provider and settings.llm_fallback_model_id:
        _add(
            settings.llm_fallback_provider,
            settings.llm_fallback_model_id,
            _is_ready(settings.llm_fallback_provider, settings.llm_fallback_model_id),
        )
    for tag in ollama_tags:
        _add("ollama", tag, ollama_online)
    for provider, model in configured_models(settings):
        _add(provider, model, _is_ready(provider, model))

    return Capabilities(
        judge_presets={preset: JudgeWeights.for_preset(preset) for preset in MissionPreset},
        navigation_features=["pointRobot", "fourWay", "eightWay", "weightedTerrain"],
        min_agents=settings.min_agents,
        models=[
            ModelCapability(provider=provider, model_id=model, configured=configured)
            for provider, model, configured in catalog
        ],
        objectives=list(list_objectives()),
        planners=[
            planner for planner in PlannerType if is_planner_supported_by_navigation(planner)
        ],
        workers=dict(zip(kinds, [bool(status) for status in health], strict=True)),
        max_agents=settings.max_agents,
        max_rounds=settings.max_rounds,
        max_active_debates=settings.max_active_debates_per_owner,
        max_active_benchmarks=settings.max_active_benchmarks_per_owner,
        features=[
            "checkpointPause",
            "benchmarks",
            "linkedReplan",
            "humanInterventions",
            "verifiedRouteSimulation",
            "jsonExport",
            "csvExport",
        ],
    )


@router.get("/scenarios")
async def scenarios(owner: Owner) -> list[Scenario]:
    return list(SCENARIOS.values())


@router.get("/scenarios/{scenario_id}")
async def get_scenario(scenario_id: str, owner: Owner) -> Scenario:
    if scenario_id not in SCENARIOS:
        raise missing()
    return SCENARIOS[scenario_id]


class NavigationValidation(RoboBaseModel):
    environment: EnvironmentSummary
    mission: MissionConstraints


class PreviewInput(RoboBaseModel):
    environment: EnvironmentInput
    planner: PlannerType = PlannerType.ASTAR
    objective: ObjectiveType = ObjectiveType.SHORTEST_PATH


class SimulationInput(RoboBaseModel):
    environment: EnvironmentInput
    path: list[GridPoint] = Field(min_length=1, max_length=3600)


class SimulationResult(RoboBaseModel):
    path: list[GridPoint]
    verification: VerificationResultAdapter


async def navigation(db, cache, settings, owner, body):
    await rate_limit(cache, settings, "navigation", owner, 30)
    return (await resolve_environment(db, owner, body, "inline"))[1]


@router.post("/navigation/validate")
async def validate(
    body: EnvironmentInput, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> NavigationValidation:
    nav = await navigation(db, cache, settings, owner, body)
    return NavigationValidation(
        environment=await nav.get_environment_summary("preview", body.mission.environment_revision),
        mission=body.mission,
    )


@router.post("/navigation/preview")
async def preview(
    body: PreviewInput, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> PathResultAdapter:
    if not is_planner_supported_by_navigation(body.planner):
        raise ApiError(422, "PLANNER_UNAVAILABLE", "Planner is unavailable.")
    nav = await navigation(db, cache, settings, owner, body.environment)
    return await nav.generate(
        GeneratePathRequest(
            session_id="preview",
            agent_id="preview",
            environment_revision=body.environment.mission.environment_revision,
            objective=body.objective,
            algorithm=body.planner,
        )
    )


@router.post("/navigation/simulate")
async def simulate(
    body: SimulationInput, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> SimulationResult:
    grid, nav = await resolve_environment(db, owner, body.environment, "simulation")
    await rate_limit(cache, settings, "navigation", owner, 30)
    if any(point.row >= grid.rows or point.col >= grid.cols for point in body.path):
        raise ApiError(422, "OUT_OF_BOUNDS", "The supplied path leaves the grid.")
    verification = await nav.evaluate(
        EvaluatePathRequest(
            session_id="simulation",
            agent_id="simulation",
            candidate_id="simulation",
            environment_revision=body.environment.mission.environment_revision,
            path=body.path,
            objective=ObjectiveType.SHORTEST_PATH,
            algorithm=PlannerType.ASTAR,
        )
    )
    return SimulationResult(path=body.path, verification=verification)
