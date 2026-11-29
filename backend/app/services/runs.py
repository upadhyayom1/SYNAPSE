"""Freeze validated run inputs and coordinate the Mongo/Redis/ARQ boundary."""

import json
import logging
from datetime import datetime
from typing import Literal

from pydantic import Field, ValidationError, model_validator
from redis.exceptions import RedisError

from app.api.errors import ApiError
from app.persistence.archive import collection_for
from app.persistence.live import LiveStore
from app.repositories.platform import (
    checksum,
    get_map_revision,
    insert_creation,
    mongo_timestamp,
    resource_id,
)
from app.schemas.agent import AgentConfig
from app.schemas.benchmark import BenchmarkBudgetPolicy, BenchmarkConfig, BenchmarkScenario
from app.schemas.common import RoboBaseModel, utc_now
from app.schemas.judge import JudgeConfig
from app.schemas.navigation import MissionConstraints
from app.schemas.orchestration import DebateConfig, ExecutionBudgets
from app.services.navigation import GridConfig, freeze_navigation
from app.workers.engine import validate_agent, validate_debate
from app.workers.queue import enqueue

log = logging.getLogger(__name__)
RunStatus = Literal[
    "CREATED",
    "QUEUED",
    "RUNNING",
    "PAUSING",
    "PAUSED",
    "CANCELLING",
    "FINALIZING",
    "ARCHIVE_PENDING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
]


class EnvironmentInput(RoboBaseModel):
    grid: GridConfig | None = None
    map_id: str | None = Field(default=None, max_length=128)
    map_revision: int | None = Field(default=None, ge=1)
    mission: MissionConstraints

    @model_validator(mode="after")
    def verify_source(self):
        if (self.grid is None) == (self.map_id is None):
            raise ValueError("Provide exactly one grid or saved map.")
        if self.map_id is not None and self.map_revision is None:
            raise ValueError("Saved maps require an explicit immutable revision.")
        if self.grid is not None and self.map_revision is not None:
            raise ValueError("An inline grid does not take a saved map revision.")
        if self.map_revision is not None and self.map_revision != self.mission.environment_revision:
            raise ValueError("Mission revision must match the saved map revision.")
        return self


class DebateInput(RoboBaseModel):
    title: str = Field(min_length=1, max_length=120)
    environment: EnvironmentInput
    agents: list[AgentConfig] = Field(min_length=2, max_length=8)
    judge: JudgeConfig = Field(default_factory=JudgeConfig)
    budgets: ExecutionBudgets = Field(default_factory=ExecutionBudgets)
    seed: int | None = Field(default=None, ge=0)


class ScenarioInput(DebateInput):
    scenario_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,24}$")
    seeds: list[int | None] = Field(default_factory=lambda: [None], min_length=1, max_length=3)
    single_agent: AgentConfig | None = None


class BenchmarkInput(RoboBaseModel):
    title: str = Field(min_length=1, max_length=120)
    scenarios: list[ScenarioInput] = Field(min_length=1, max_length=3)
    budget_policy: BenchmarkBudgetPolicy = BenchmarkBudgetPolicy.UNRESTRICTED
    reuse_frozen_initial_proposals: bool = True

    @model_validator(mode="after")
    def scenario_limits(self):
        if len({item.scenario_id for item in self.scenarios}) != len(self.scenarios):
            raise ValueError("Scenario IDs must be unique.")
        if sum(len(item.seeds) for item in self.scenarios) > 4:
            raise ValueError("A benchmark supports at most four seeded trials.")
        return self


class RunSummary(RoboBaseModel):
    session_id: str
    title: str
    status: RunStatus
    created_at: datetime
    updated_at: datetime
    metadata_version: int
    parent_session_id: str | None = None
    outcome: str | None = None
    archive_status: Literal["COMMITTED", "PENDING", "NOT_STARTED"] = "NOT_STARTED"


class RunCreation(RoboBaseModel):
    session_id: str
    status: Literal["CREATED"] = "CREATED"
    state_version: int = 1
    attempt: int = 1
    archive_status: Literal["NOT_STARTED"] = "NOT_STARTED"
    created_at: datetime


class CommandInput(RoboBaseModel):
    expected_version: int = Field(ge=1, le=100000)


class CommandReceipt(RoboBaseModel):
    session_id: str
    status: RunStatus
    state_version: int
    command_id: str
    job_id: str | None = None
    attempt: int = 1


class Snapshot(RoboBaseModel):
    v: int = 1
    session_id: str
    attempt: int = 1
    environment_revision: int
    status: RunStatus
    state_version: int
    cursor: str
    source: Literal["redis", "mongo"]
    archive_status: Literal["COMMITTED", "PENDING", "NOT_STARTED"] = "NOT_STARTED"
    trace_complete: bool | None = None
    phase: str | None = None
    round: int = 0
    event_count: int = 0
    candidate_summaries: list[dict] = Field(default_factory=list)
    message_summaries: list[dict] = Field(default_factory=list)
    message_count: int = 0
    verdict: dict | None = None


async def resolve_environment(db, owner_id, body: EnvironmentInput, sid):
    if body.map_id:
        saved = await get_map_revision(db, body.map_id, owner_id, body.map_revision)
        grid = GridConfig.model_validate(saved["grid"])
        environment_id = body.map_id
    else:
        grid = body.grid
        environment_id = sid
    mission = body.mission
    if mission.robot_radius_m > 0:
        raise ApiError(
            422, "ROBOT_MODEL_UNAVAILABLE", "The current verifier supports a point robot only."
        )
    if mission.max_search_expansions != 50000:
        raise ApiError(
            422,
            "CUSTOM_SEARCH_LIMIT_UNAVAILABLE",
            "The current planner adapter does not accept custom expansion limits.",
        )
    if mission.turn_delay_s > 3600 or not 0.1 <= mission.robot_speed_mps <= 1000:
        raise ApiError(422, "MISSION_LIMIT", "Robot speed or turn delay exceeds modeled limits.")
    try:
        nav = freeze_navigation(grid, environment_id, mission)
    except ValueError as exc:
        raise ApiError(422, "INVALID_MISSION", "The mission conflicts with the grid.") from exc
    return grid, nav


async def prepare_debate(db, settings, owner, sid, body):
    grid, nav = await resolve_environment(db, owner, body.environment, sid)
    mission = body.environment.mission
    summary = await nav.get_environment_summary(sid, mission.environment_revision)
    try:
        config = DebateConfig(
            session_id=sid,
            environment_summary=summary,
            mission_constraints=mission,
            agents=body.agents,
            judge=body.judge,
            budgets=body.budgets,
            seed=body.seed,
            pause_mode="interrupt",
        )
    except ValidationError as exc:
        raise ApiError(422, "INVALID_DEBATE", "Canonical debate configuration is invalid.") from exc
    validate_debate(config, settings)
    return config, grid


async def prepare_benchmark(db, settings, owner, sid, body):
    # There are three sequential arms per seed in the engine's comparable experiment.
    upper_bound_s = 3 * sum(
        len(item.seeds) * item.budgets.max_duration_s for item in body.scenarios
    )
    if upper_bound_s > settings.job_timeout_s - 30:
        raise ApiError(
            422,
            "BENCHMARK_BUDGET_LIMIT",
            "The sum of arm deadline budgets exceeds the worker deadline.",
        )
    scenarios = []
    grids = []
    for entry in body.scenarios:
        debate, grid = await prepare_debate(db, settings, owner, sid, entry)
        if entry.single_agent:
            validate_agent(entry.single_agent, settings)
        scenarios.append(
            BenchmarkScenario(
                scenario_id=entry.scenario_id,
                name=entry.title,
                environment_summary=debate.environment_summary,
                mission_constraints=debate.mission_constraints,
                agents=debate.agents,
                judge=debate.judge,
                budgets=debate.budgets,
                seeds=entry.seeds,
                single_agent=entry.single_agent,
            )
        )
        grids.append(grid.model_dump(mode="json"))
    config = BenchmarkConfig(
        benchmark_id=sid,
        name=body.title,
        scenarios=scenarios,
        budget_policy=body.budget_policy,
        reuse_frozen_initial_proposals=body.reuse_frozen_initial_proposals,
    )
    return config, grids


async def initialize_run(db, store, kind, owner, key, body, *, parent=None, action=None):
    action = action or kind
    request_hash = checksum([parent, body.model_dump(mode="json", by_alias=True)])
    sid = resource_id(owner, action, key)
    collection = db[collection_for(kind)]
    row = await collection.find_one({"_id": sid, "owner_id": owner})
    if row is not None and row["request_hash"] != request_hash:
        raise ApiError(409, "IDEMPOTENCY_CONFLICT", "This key already has a different request.")
    if row is None:
        if kind == "debate":
            config, grid = await prepare_debate(db, store.settings, owner, sid, body)
            frozen = {"grid": grid.model_dump(mode="json")}
            revision = config.environment_summary.environment_revision
        else:
            config, grids = await prepare_benchmark(db, store.settings, owner, sid, body)
            frozen = {"grids": grids}
            revision = 1
        now = mongo_timestamp()
        row = await insert_creation(
            collection,
            {
                "_id": sid,
                "owner_id": owner,
                "deleted": False,
                "schema_version": 1,
                "status": "CREATED",
                "created_at": now,
                "updated_at": now,
                "archive": None,
                "title": body.title,
                "metadata_version": 1,
                "parent_id": parent,
                "config": config.model_dump(mode="json"),
                "revision": revision,
                **frozen,
            },
            request_hash,
        )
    if row["status"] == "CREATED" and not row.get("archive"):
        await store.initialize(kind, sid, owner, row["revision"])
    return row


async def get_state(store, kind, row):
    sid = row["_id"]
    try:
        state = await store.state(kind, sid)
    except RedisError:
        if not row.get("archive"):
            raise
        state = {}
    if state:
        summaries = json.loads(state.get("candidate_summaries", "{}"))
        return Snapshot(
            session_id=sid,
            environment_revision=row["revision"],
            status=state["status"],
            state_version=int(state["version"]),
            cursor=state["cursor"],
            source="redis",
            archive_status=archive_state(row, state["status"]),
            trace_complete=(state["trace_complete"] == "1" if "trace_complete" in state else None),
            phase=state["phase"],
            round=int(state["round"]),
            event_count=int(state["event_count"]),
            candidate_summaries=list(summaries.values()),
            message_summaries=json.loads(state.get("recent_messages", "[]")),
            message_count=int(state.get("message_count", 0)),
            verdict=json.loads(state["verdict"]) if state.get("verdict") else None,
        )
    if manifest := row.get("archive"):
        return Snapshot(
            session_id=sid,
            environment_revision=row["revision"],
            status=manifest["status"],
            state_version=manifest["state_version"],
            cursor=manifest["cursor"],
            source="mongo",
            archive_status="COMMITTED",
            trace_complete=manifest["trace_complete"],
            event_count=manifest["events"]["count"],
        )
    if row["status"] == "CREATED":
        await store.initialize(kind, sid, row["owner_id"], row["revision"])
        return await get_state(store, kind, row)
    raise ApiError(503, "LIVE_STATE_UNAVAILABLE", "The run's live state is unavailable.")


def archive_state(row, status):
    if row.get("archive") or status in {"COMPLETED", "FAILED", "CANCELLED"}:
        return "COMMITTED"
    return "PENDING" if status in {"FINALIZING", "ARCHIVE_PENDING"} else "NOT_STARTED"


async def run_summary(store, kind, row):
    if row.get("archive"):
        status = row["archive"]["status"]
    else:
        state = await store.state(kind, row["_id"])
        status = state.get("status", row["status"])
    return RunSummary(
        session_id=row["_id"],
        title=row["title"],
        status=status,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        metadata_version=row["metadata_version"],
        parent_session_id=row["parent_id"],
        archive_status=archive_state(row, status),
        outcome=(row.get("archive") or {}).get("outcome"),
    )


async def dispatch_command(
    db, queue, store: LiveStore, kind, row, action, version, key, intervention=None
):
    sid = row["_id"]
    receipt = await store.command(
        kind,
        sid,
        row["owner_id"],
        action,
        version,
        key,
        intervention,
    )
    if action in {"start", "resume", "cancel"} and receipt["jobId"]:
        collection = db[collection_for(kind)]
        await collection.update_one(
            {
                "_id": sid,
                "owner_id": row["owner_id"],
                "archive": None,
                "$or": [
                    {"milestone_version": {"$lt": receipt["stateVersion"]}},
                    {"milestone_version": {"$exists": False}},
                ],
            },
            {
                "$set": {
                    "status": receipt["status"],
                    "milestone_version": receipt["stateVersion"],
                    "updated_at": utc_now(),
                }
            },
        )
        try:
            await enqueue(queue, store, kind, sid, receipt["jobId"])
        except RedisError:
            log.warning("Queue enqueue deferred to reconciler run=%s", sid)
    return CommandReceipt.model_validate(receipt)
