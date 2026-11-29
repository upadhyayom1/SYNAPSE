"""Owner-scoped saved environments and agent presets."""

import re
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, Query, Response
from pydantic import Field
from pymongo import ReturnDocument

from app.api.dependencies import Config, Mongo
from app.api.errors import ApiError
from app.auth.accounts import Owner
from app.repositories.platform import (
    Page,
    ResourceName,
    checksum,
    get_map_revision,
    insert_creation,
    mongo_timestamp,
    owned,
    page,
    resource_id,
)
from app.schemas.agent import AgentConfig
from app.schemas.common import utc_now
from app.services.navigation import GridConfig

router = APIRouter(tags=["Saved resources"])
Idempotency = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]
PageLimit = Annotated[int, Query(ge=1, le=100)]
Revision = Annotated[int, Query(ge=1)]


class MapInput(ResourceName):
    grid: GridConfig


class MapUpdate(MapInput):
    expected_revision: int = Field(ge=1)


class MapView(MapInput):
    id: str
    revision: int
    created_at: datetime
    updated_at: datetime


class PresetInput(ResourceName):
    agent: AgentConfig


class PresetUpdate(PresetInput):
    expected_revision: int = Field(ge=1)


class PresetView(PresetInput):
    id: str
    revision: int
    created_at: datetime
    updated_at: datetime


def view(document, cls):
    return cls(
        id=document["_id"],
        **{
            k: document[k]
            for k in (
                "name",
                "revision",
                "created_at",
                "updated_at",
                "grid" if cls is MapView else "agent",
            )
        },
    )


async def create_saved(collection, kind, body, user_id, key, cls):
    values = body.model_dump(mode="json")
    now = mongo_timestamp()
    row = await insert_creation(
        collection,
        {
            **values,
            "_id": resource_id(user_id, kind, key),
            "owner_id": user_id,
            "revision": 1,
            "created_at": now,
            "updated_at": now,
            "deleted": False,
            "creation": values,
        },
        checksum(values),
    )
    return view({**row, **row["creation"], "revision": 1, "updated_at": row["created_at"]}, cls)


async def list_saved(collection, kind, user_id, limit, cursor, cls, search=None):
    filters = {"name": {"$regex": re.escape(search), "$options": "i"}} if search else None
    rows, next_cursor = await page(
        collection, user_id, [kind, user_id, search], cursor, limit, filters=filters
    )
    return Page(
        items=[view(row, cls) for row in rows],
        next_cursor=next_cursor,
        has_more=next_cursor is not None,
    )


def revision_conflict():
    return ApiError(409, "REVISION_CONFLICT", "The saved resource revision changed.")


async def update_saved(collection, resource, user_id, body, cls):
    row = await collection.find_one_and_update(
        {
            "_id": resource,
            "owner_id": user_id,
            "deleted": False,
            "revision": body.expected_revision,
        },
        {
            "$set": {
                **body.model_dump(mode="json", exclude={"expected_revision"}),
                "updated_at": utc_now(),
            },
            "$inc": {"revision": 1},
        },
        return_document=ReturnDocument.AFTER,
    )
    if row is None:
        await owned(collection, resource, user_id)
        raise revision_conflict()
    return view(row, cls)


async def delete_saved(collection, resource, user_id, revision=None):
    row = await owned(collection, resource, user_id)
    expected = row["revision"] if revision is None else revision
    result = await collection.update_one(
        {"_id": resource, "owner_id": user_id, "revision": expected, "deleted": False},
        {"$set": {"deleted": True, "updated_at": utc_now()}},
    )
    if not result.modified_count:
        raise revision_conflict()
    return Response(status_code=204)


@router.post("/maps", status_code=201)
async def create_map(body: MapInput, user_id: Owner, db: Mongo, key: Idempotency) -> MapView:
    return await create_saved(db.maps, "map", body, user_id, key, MapView)


@router.get("/maps")
async def maps(
    user_id: Owner,
    db: Mongo,
    limit: PageLimit = 25,
    cursor: str | None = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
) -> Page[MapView]:
    return await list_saved(db.maps, "maps", user_id, limit, cursor, MapView, search)


@router.get("/maps/{resource}")
async def get_map(
    resource: str, user_id: Owner, db: Mongo, revision: Revision | None = None
) -> MapView:
    return view(await get_map_revision(db, resource, user_id, revision), MapView)


@router.put("/maps/{resource}")
async def update_map(resource: str, body: MapUpdate, user_id: Owner, db: Mongo) -> MapView:
    current = await owned(db.maps, resource, user_id)
    if body.expected_revision != current["revision"]:
        raise revision_conflict()
    selector = {"resource_id": resource, "owner_id": user_id, "revision": current["revision"]}
    await db.map_revisions.update_one(
        selector,
        {
            "$setOnInsert": {
                "snapshot": {k: current[k] for k in ("name", "grid", "revision", "updated_at")}
            }
        },
        upsert=True,
    )
    return await update_saved(db.maps, resource, user_id, body, MapView)


@router.delete("/maps/{resource}", status_code=204)
async def delete_map(resource: str, user_id: Owner, db: Mongo, revision: Revision | None = None):
    return await delete_saved(db.maps, resource, user_id, revision)


@router.post("/agent-presets", status_code=201)
async def create_preset(
    body: PresetInput, user_id: Owner, db: Mongo, settings: Config, key: Idempotency
) -> PresetView:
    from app.workers.engine import validate_agent

    validate_agent(body.agent, settings)
    return await create_saved(db.agent_presets, "agent-preset", body, user_id, key, PresetView)


@router.get("/agent-presets")
async def presets(
    user_id: Owner, db: Mongo, limit: PageLimit = 25, cursor: str | None = None
) -> Page[PresetView]:
    return await list_saved(db.agent_presets, "agent-presets", user_id, limit, cursor, PresetView)


@router.get("/agent-presets/{resource}")
async def get_preset(resource: str, user_id: Owner, db: Mongo) -> PresetView:
    return view(await owned(db.agent_presets, resource, user_id), PresetView)


@router.put("/agent-presets/{resource}")
async def update_preset(
    resource: str, body: PresetUpdate, user_id: Owner, db: Mongo, settings: Config
) -> PresetView:
    from app.workers.engine import validate_agent

    validate_agent(body.agent, settings)
    return await update_saved(db.agent_presets, resource, user_id, body, PresetView)


@router.delete("/agent-presets/{resource}", status_code=204)
async def delete_preset(resource: str, user_id: Owner, db: Mongo):
    return await delete_saved(db.agent_presets, resource, user_id)
