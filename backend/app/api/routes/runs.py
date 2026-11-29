"""Debate and benchmark API, including owned archived history and live SSE."""

import csv
import io
import json
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import Field
from pymongo import ReturnDocument
from redis.exceptions import RedisError

from app.api.dependencies import Cache, Config, Mongo, rate_limit
from app.api.errors import ApiError
from app.api.routes.resources import Idempotency, PageLimit
from app.auth.accounts import Owner
from app.persistence.archive import archive_scope, collection_for, read_result, require_archive
from app.persistence.live import TERMINAL, LiveStore
from app.repositories.platform import (
    Page,
    checksum,
    decode_cursor,
    encode_cursor,
    missing,
    mongo_timestamp,
    owned,
    page,
)
from app.schemas.benchmark import BenchmarkConfig, BenchmarkResult, BenchmarkRunRecord
from app.schemas.common import RoboBaseModel, utc_now
from app.schemas.events import DebateEvent
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResultAdapter
from app.schemas.orchestration import DebateConfig, DebateResult, HumanInterventionRequest
from app.services.navigation import GridConfig
from app.services.runs import (
    BenchmarkInput,
    CommandInput,
    CommandReceipt,
    DebateInput,
    EnvironmentInput,
    RunCreation,
    RunStatus,
    RunSummary,
    Snapshot,
    dispatch_command,
    get_state,
    initialize_run,
    run_summary,
)
from app.streaming.sse import stream_response, validate_cursor

router = APIRouter(tags=["Runs"])
STREAM = {200: {"content": {"text/event-stream": {}}}}
EXPORT = {200: {"content": {"application/json": {}, "text/csv": {}}}}


class DebateDetail(RoboBaseModel):
    summary: RunSummary
    config: DebateConfig
    grid: GridConfig


class BenchmarkDetail(RoboBaseModel):
    summary: RunSummary
    config: BenchmarkConfig
    result: BenchmarkResult | None = None
    trace_complete: bool | None = None
    error_code: str | None = None


class MetadataUpdate(RoboBaseModel):
    expected_metadata_version: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=120)


class HistoryEvent(RoboBaseModel):
    cursor: str
    event: DebateEvent


class ReplayPage(Page[HistoryEvent]):
    source: Literal["redis", "mongo"]
    trace_complete: bool | None


class HumanChoice(RoboBaseModel):
    candidate_id: str
    reason: str
    selected_at: datetime


class DebateResults(RoboBaseModel):
    status: str
    committed_at: datetime
    trace_complete: bool
    result: DebateResult | None
    error_code: str | None
    human_choice: HumanChoice | None = None


class CandidateDetails(RoboBaseModel):
    candidate: PathResultAdapter | None = None
    evidence: EvidenceRecord | None = None
    live_events: list[DebateEvent] = Field(default_factory=list)


class InterventionInput(CommandInput):
    reason: str = Field(min_length=1, max_length=400)
    target_agent_id: str | None = Field(default=None, max_length=128)
    target_candidate_id: str | None = Field(default=None, max_length=128)
    target_message_id: str | None = Field(default=None, max_length=128)
    evidence_ids: list[str] = Field(default_factory=list, max_length=16)


class OverrideInput(RoboBaseModel):
    candidate_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=1, max_length=400)


class RerunInput(RoboBaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=120)


class ReplanInput(RerunInput):
    environment: EnvironmentInput


async def get_run(db, kind, sid, owner):
    return await owned(db[collection_for(kind)], sid, owner)


def creation(row):
    return RunCreation(session_id=row["_id"], created_at=row["created_at"])


async def command(request, db, store, kind, sid, owner, action, body, key, intervention=None):
    row = await get_run(db, kind, sid, owner)
    await rate_limit(store.redis, store.settings, "controls", owner, 120)
    return await dispatch_command(
        db,
        request.app.state.queue,
        store,
        kind,
        row,
        action,
        body.expected_version,
        key,
        intervention,
    )


@router.post("/debates", status_code=201)
async def create_debate(
    body: DebateInput, owner: Owner, db: Mongo, cache: Cache, settings: Config, key: Idempotency
) -> RunCreation:
    await rate_limit(cache, settings, "create-debate", owner, 30)
    return creation(
        await initialize_run(db, LiveStore(cache, settings), "debate", owner, key, body)
    )


@router.post("/benchmarks", status_code=202)
async def create_benchmark(
    body: BenchmarkInput,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> CommandReceipt:
    await rate_limit(cache, settings, "create-benchmark", owner, 10)
    store = LiveStore(cache, settings)
    row = await initialize_run(db, store, "benchmark", owner, key, body)
    return await dispatch_command(
        db,
        request.app.state.queue,
        store,
        "benchmark",
        row,
        "start",
        1,
        key,
    )


async def list_runs(db, store, kind, owner, cursor, limit, status=None, outcome=None):
    scope = [kind, owner, status, outcome]
    filters = {"archive.outcome": outcome} if outcome else {}
    if status in TERMINAL:
        filters["status"] = status
    collection = db[collection_for(kind)]
    rows, next_cursor = await page(collection, owner, scope, cursor, limit, filters=filters)
    summaries = [await run_summary(store, kind, row) for row in rows]
    return Page(
        items=[summary for summary in summaries if status is None or summary.status == status],
        next_cursor=next_cursor,
        has_more=next_cursor is not None,
    )


@router.get("/debates")
async def debates(
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    limit: PageLimit = 25,
    cursor: str | None = None,
    status: RunStatus | None = None,
    outcome: Annotated[str | None, Query(max_length=80)] = None,
) -> Page[RunSummary]:
    return await list_runs(
        db, LiveStore(cache, settings), "debate", owner, cursor, limit, status, outcome
    )


@router.get("/benchmarks")
async def benchmarks(
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    limit: PageLimit = 25,
    cursor: str | None = None,
    status: RunStatus | None = None,
) -> Page[RunSummary]:
    return await list_runs(
        db, LiveStore(cache, settings), "benchmark", owner, cursor, limit, status
    )


@router.get("/debates/{sid}")
async def debate(sid: str, owner: Owner, db: Mongo, cache: Cache, settings: Config) -> DebateDetail:
    row = await get_run(db, "debate", sid, owner)
    return DebateDetail(
        summary=await run_summary(LiveStore(cache, settings), "debate", row),
        config=row["config"],
        grid=row["grid"],
    )


@router.get("/benchmarks/{sid}")
async def benchmark(
    sid: str, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> BenchmarkDetail:
    row = await get_run(db, "benchmark", sid, owner)
    archive = row.get("archive")
    return BenchmarkDetail(
        summary=await run_summary(LiveStore(cache, settings), "benchmark", row),
        config=row["config"],
        result=await read_result(db, row) if archive else None,
        trace_complete=archive["trace_complete"] if archive else None,
        error_code=archive["error"] if archive else None,
    )


@router.patch("/debates/{sid}")
async def update_debate(
    sid: str, body: MetadataUpdate, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> RunSummary:
    await get_run(db, "debate", sid, owner)
    row = await db.debate_sessions.find_one_and_update(
        {
            "_id": sid,
            "owner_id": owner,
            "deleted": False,
            "metadata_version": body.expected_metadata_version,
        },
        {"$set": {"title": body.title, "updated_at": utc_now()}, "$inc": {"metadata_version": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if row is None:
        raise ApiError(409, "REVISION_CONFLICT", "Run metadata changed.")
    return await run_summary(LiveStore(cache, settings), "debate", row)


@router.get("/debates/{sid}/state")
async def debate_state(
    sid: str, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> Snapshot:
    return await get_state(
        LiveStore(cache, settings), "debate", await get_run(db, "debate", sid, owner)
    )


@router.get("/benchmarks/{sid}/state")
async def benchmark_state(
    sid: str, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> Snapshot:
    return await get_state(
        LiveStore(cache, settings),
        "benchmark",
        await get_run(db, "benchmark", sid, owner),
    )


@router.get("/debates/{sid}/stream", response_class=Response, responses=STREAM)
async def debate_stream(
    sid: str,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    after: str | None = None,
):
    return await stream_response(
        request,
        db,
        LiveStore(cache, settings),
        "debate",
        await get_run(db, "debate", sid, owner),
        after,
    )


@router.get("/benchmarks/{sid}/stream", response_class=Response, responses=STREAM)
async def benchmark_stream(
    sid: str,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    after: str | None = None,
):
    return await stream_response(
        request,
        db,
        LiveStore(cache, settings),
        "benchmark",
        await get_run(db, "benchmark", sid, owner),
        after,
    )


@router.post("/debates/{sid}/start", status_code=202)
async def start(
    sid: str,
    body: CommandInput,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> CommandReceipt:
    return await command(
        request, db, LiveStore(cache, settings), "debate", sid, owner, "start", body, key
    )


@router.post("/debates/{sid}/pause", status_code=202)
async def pause(
    sid: str,
    body: CommandInput,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> CommandReceipt:
    return await command(
        request, db, LiveStore(cache, settings), "debate", sid, owner, "pause", body, key
    )


@router.post("/debates/{sid}/resume", status_code=202)
async def resume(
    sid: str,
    body: CommandInput,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> CommandReceipt:
    return await command(
        request, db, LiveStore(cache, settings), "debate", sid, owner, "resume", body, key
    )


@router.post("/debates/{sid}/cancel", status_code=202)
async def cancel(
    sid: str,
    body: CommandInput,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> CommandReceipt:
    return await command(
        request, db, LiveStore(cache, settings), "debate", sid, owner, "cancel", body, key
    )


@router.post("/benchmarks/{sid}/cancel", status_code=202)
async def cancel_benchmark(
    sid: str,
    body: CommandInput,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> CommandReceipt:
    return await command(
        request, db, LiveStore(cache, settings), "benchmark", sid, owner, "cancel", body, key
    )


async def submit_intervention(request, db, store, sid, owner, body, key, kind):
    command_id = checksum([sid, kind, key])[:40]
    item = HumanInterventionRequest(
        **body.model_dump(exclude={"expected_version"}),
        user_id=owner,
        intervention_id=command_id,
        type=kind,
    )
    return await command(
        request,
        db,
        store,
        "debate",
        sid,
        owner,
        "intervention",
        body,
        key,
        item.model_dump(mode="json", exclude={"created_at"}),
    )


@router.post("/debates/{sid}/challenge", status_code=202)
async def challenge(
    sid: str,
    body: InterventionInput,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> CommandReceipt:
    return await submit_intervention(
        request, db, LiveStore(cache, settings), sid, owner, body, key, "challenge"
    )


@router.post("/debates/{sid}/round-request", status_code=202)
async def round_request(
    sid: str,
    body: InterventionInput,
    request: Request,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> CommandReceipt:
    return await submit_intervention(
        request, db, LiveStore(cache, settings), sid, owner, body, key, "request_round"
    )


async def fork_run(db, store, sid, owner, body, key, action):
    await rate_limit(store.redis, store.settings, "create-debate", owner, 30)
    row = await get_run(db, "debate", sid, owner)
    config = DebateConfig.model_validate(row["config"])
    if action == "replan":
        environment = body.environment
        if environment.mission.environment_revision <= row["revision"]:
            raise ApiError(
                422, "INVALID_REVISION", "Replanning requires a newer environment revision."
            )
    else:
        environment = EnvironmentInput(grid=row["grid"], mission=config.mission_constraints)
    return creation(
        await initialize_run(
            db,
            store,
            "debate",
            owner,
            key,
            DebateInput(
                title=body.title or config.metadata.get("title", f"{action.title()} of {sid[:8]}"),
                environment=environment,
                agents=config.agents,
                judge=(
                    config.judge
                    if action == "rerun"
                    else config.judge.model_copy(update={"anchors": {}})
                ),
                budgets=config.budgets,
                seed=config.seed,
            ),
            parent=sid,
            action=f"{action}:{sid}",
        )
    )


@router.post("/debates/{sid}/rerun", status_code=201)
async def rerun(
    sid: str,
    body: RerunInput,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> RunCreation:
    return await fork_run(db, LiveStore(cache, settings), sid, owner, body, key, "rerun")


@router.post("/debates/{sid}/replan", status_code=201)
async def replan(
    sid: str,
    body: ReplanInput,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    key: Idempotency,
) -> RunCreation:
    return await fork_run(db, LiveStore(cache, settings), sid, owner, body, key, "replan")


@router.delete("/debates/{sid}", status_code=204)
async def delete_debate(sid: str, owner: Owner, db: Mongo):
    row = await get_run(db, "debate", sid, owner)
    require_archive(row)
    await db.debate_sessions.update_one(
        {"_id": sid, "owner_id": owner, "status": {"$in": list(TERMINAL)}},
        {"$set": {"deleted": True, "updated_at": utc_now()}},
    )


@router.get("/debates/{sid}/results")
async def results(sid: str, owner: Owner, db: Mongo) -> DebateResults:
    row = await get_run(db, "debate", sid, owner)
    archive = require_archive(row)
    return DebateResults(
        status=archive["status"],
        committed_at=archive["committed_at"],
        trace_complete=archive["trace_complete"],
        result=await read_result(db, row),
        error_code=archive["error"],
        human_choice=(row.get("human_choice") or {}).get("choice"),
    )


@router.post("/debates/{sid}/override")
async def override(
    sid: str, body: OverrideInput, owner: Owner, db: Mongo, key: Idempotency
) -> HumanChoice:
    row = await get_run(db, "debate", sid, owner)
    result = await read_result(db, row)
    result = DebateResult.model_validate(result) if result else None
    if (
        not result
        or not result.verdict
        or not any(c.candidate_id == body.candidate_id for c in result.verdict.ranked_candidates)
        or row["status"] != "COMPLETED"
    ):
        raise ApiError(
            422, "INELIGIBLE_CANDIDATE", "Select a candidate ranked eligible by the judge."
        )
    choice = HumanChoice(**body.model_dump(), selected_at=mongo_timestamp())
    proposal = {"choice": choice.model_dump(mode="json"), "key": checksum(key)}
    written = await db.debate_sessions.find_one_and_update(
        {"_id": sid, "owner_id": owner, "deleted": False, "human_choice": None},
        {"$set": {"human_choice": proposal}},
        return_document=ReturnDocument.AFTER,
    )
    if written is not None:
        return choice
    previous = (await get_run(db, "debate", sid, owner)).get("human_choice")
    if previous and previous["key"] == proposal["key"]:
        saved = HumanChoice.model_validate(previous["choice"])
        if saved.model_dump(exclude={"selected_at"}) == body.model_dump():
            return saved
    raise ApiError(409, "OVERRIDE_CONFLICT", "An audited human selection already exists.")


async def archive_item(db, row, key):
    item = await db.candidate_evidence.find_one({**archive_scope(row), "item_key": key})
    if item is None:
        raise missing()
    return json.loads(item["payload"])


@router.get("/debates/{sid}/candidates/{candidate_id}")
async def candidate(
    sid: str, candidate_id: str, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> CandidateDetails:
    row = await get_run(db, "debate", sid, owner)
    if row.get("archive"):
        value = PathResultAdapter.model_validate(
            await archive_item(db, row, f"candidates:{candidate_id}"),
        )
        evidence = (
            await archive_item(db, row, f"evidence:{value.verification.evidence_id}")
            if value.verification
            else None
        )
        return CandidateDetails(candidate=value, evidence=evidence)
    store = LiveStore(cache, settings)
    events = await cache.hmget(
        store.key("debate", sid, "candidates"),
        f"{candidate_id}:path.generated",
        f"{candidate_id}:path.verified",
    )
    if not any(events):
        raise missing()
    return CandidateDetails(live_events=[DebateEvent.model_validate_json(e) for e in events if e])


@router.get("/debates/{sid}/evidence/{evidence_id}")
async def evidence(
    sid: str, evidence_id: str, owner: Owner, db: Mongo, cache: Cache, settings: Config
) -> CandidateDetails:
    row = await get_run(db, "debate", sid, owner)
    if row.get("archive"):
        return CandidateDetails(evidence=await archive_item(db, row, f"evidence:{evidence_id}"))
    store = LiveStore(cache, settings)
    event = await cache.hget(store.key("debate", sid, "evidence"), evidence_id)
    if not event:
        raise missing()
    return CandidateDetails(live_events=[DebateEvent.model_validate_json(event)])


async def replay(db, store, kind, row, cursor, limit):
    sid = row["_id"]
    scope = [kind, row["owner_id"], sid, "events"]
    position = decode_cursor(cursor, scope)
    if position is not None:
        validate_cursor(position)
    manifest = row.get("archive")
    try:
        state = await store.state(kind, sid)
    except RedisError:
        if not manifest:
            raise
        state = {}
    if state:
        stream = store.key(kind, sid, "events")
        if position and not await store.redis.xrange(stream, min=position, max=position, count=1):
            raise ApiError(409, "STREAM_RESET_REQUIRED", "Cursor is unavailable. Refresh state.")
        entries = await store.redis.xrange(
            stream,
            min=f"({position}" if position else "-",
            count=limit + 1,
        )
        rows = [(redis_id, data["event"]) for redis_id, data in entries]
    else:
        require_archive(row)
        query = archive_scope(row)
        if position:
            marker = await db.debate_events.find_one({**query, "cursor": position}, {"sequence": 1})
            if not marker:
                raise ApiError(409, "STREAM_RESET_REQUIRED", "Restart archived event replay.")
            query["sequence"] = {"$gt": marker["sequence"]}
        events = await db.debate_events.find(query).sort("sequence", 1).limit(limit + 1).to_list()
        rows = [(event["cursor"], event["payload"]) for event in events]
    more = len(rows) > limit
    items = [
        HistoryEvent(cursor=redis_id, event=DebateEvent.model_validate_json(data))
        for redis_id, data in rows[:limit]
    ]
    return ReplayPage(
        items=items,
        next_cursor=encode_cursor(scope, items[-1].cursor) if more else None,
        has_more=more,
        source="redis" if state else "mongo",
        trace_complete=manifest["trace_complete"] if manifest else None,
    )


@router.get("/debates/{sid}/events")
async def events(
    sid: str,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    cursor: str | None = None,
    limit: PageLimit = 25,
) -> ReplayPage:
    return await replay(
        db,
        LiveStore(cache, settings),
        "debate",
        await get_run(db, "debate", sid, owner),
        cursor,
        limit,
    )


@router.get("/benchmarks/{sid}/events")
async def benchmark_events(
    sid: str,
    owner: Owner,
    db: Mongo,
    cache: Cache,
    settings: Config,
    cursor: str | None = None,
    limit: PageLimit = 25,
) -> ReplayPage:
    return await replay(
        db,
        LiveStore(cache, settings),
        "benchmark",
        await get_run(db, "benchmark", sid, owner),
        cursor,
        limit,
    )


@router.get("/benchmarks/{sid}/trials")
async def trials(
    sid: str, owner: Owner, db: Mongo, cursor: str | None = None, limit: PageLimit = 25
) -> Page[BenchmarkRunRecord]:
    row = await get_run(db, "benchmark", sid, owner)
    require_archive(row)
    scope = [owner, sid, "trials"]
    position = decode_cursor(cursor, scope, type_=int)
    query = archive_scope(row)
    if position is not None:
        query["sequence"] = {"$gt": position}
    rows = await db.benchmark_trials.find(query).sort("sequence", 1).limit(limit + 1).to_list()
    items = [BenchmarkRunRecord.model_validate_json(item["payload"]) for item in rows[:limit]]
    more = len(rows) > limit
    return Page(
        items=items,
        has_more=more,
        next_cursor=encode_cursor(scope, rows[limit - 1]["sequence"]) if more else None,
    )


def csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if (
        isinstance(value, str)
        and value
        and (ord(value[0]) < 32 or value[0] == "\x7f" or value.lstrip()[:1] in {"=", "+", "-", "@"})
    ):
        return "'" + value
    return value


async def export_run(db, kind, sid, owner, format_):
    row = await get_run(db, kind, sid, owner)
    archive = require_archive(row)
    result = await read_result(db, row)
    headers = {
        "Content-Disposition": f'attachment; filename="{kind}-{sid}.{format_}"',
        "Cache-Control": "no-store",
    }
    envelope = {
        "schemaVersion": archive["schema_version"],
        "sessionId": sid,
        "status": archive["status"],
        "traceComplete": archive["trace_complete"],
        "errorCode": archive["error"],
        "result": result,
        "humanChoice": (row.get("human_choice") or {}).get("choice"),
    }
    query = archive_scope(row)

    async def json_chunks():
        yield json.dumps(envelope, separators=(",", ":"))[:-1] + ',"events":['
        separator = ""
        async for item in db.debate_events.find(query).sort("sequence", 1):
            yield separator + '{"cursor":' + json.dumps(item["cursor"]) + ',"event":'
            yield item["payload"] + "}"
            separator = ","
        yield "]}"

    async def csv_chunks():
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)

        def line(values):
            writer.writerow([csv_cell(value) for value in values])
            chunk = buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
            return chunk

        yield line(["sessionId", "status", "kind", "id", "payload"])
        yield line(
            [
                sid,
                archive["status"],
                "summary",
                "",
                {k: v for k, v in envelope.items() if k != "result"},
            ]
        )
        for name, value in (result or {}).items():
            if isinstance(value, dict) and name in {"candidates", "evidence", "initialProposals"}:
                for key, item in value.items():
                    yield line([sid, archive["status"], name, key, item])
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    yield line([sid, archive["status"], name, index, {"value": item}])
            else:
                yield line([sid, archive["status"], name, "", {"value": value}])
        async for item in db.debate_events.find(query).sort("sequence", 1):
            yield line(
                [sid, archive["status"], "event", item["cursor"], json.loads(item["payload"])]
            )

    return StreamingResponse(
        json_chunks() if format_ == "json" else csv_chunks(),
        headers=headers,
        media_type="application/json" if format_ == "json" else "text/csv",
    )


@router.get("/debates/{sid}/export", response_class=Response, responses=EXPORT)
async def export_debate(
    sid: str,
    owner: Owner,
    db: Mongo,
    format_: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
):
    return await export_run(db, "debate", sid, owner, format_)


@router.get("/benchmarks/{sid}/export", response_class=Response, responses=EXPORT)
async def export_benchmark(
    sid: str,
    owner: Owner,
    db: Mongo,
    format_: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
):
    return await export_run(db, "benchmark", sid, owner, format_)
