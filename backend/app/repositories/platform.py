"""Mongo indexes, owner-scoped lookups and cursor pagination."""

import base64
import binascii
import json
from datetime import datetime
from hashlib import sha256

from pydantic import Field
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

from app.api.errors import ApiError
from app.schemas.common import RoboBaseModel, utc_now


class Page[T](RoboBaseModel):
    items: list[T]
    next_cursor: str | None
    has_more: bool


def mongo_timestamp():
    now = utc_now()
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


def canonical(value) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


def checksum(value) -> str:
    return sha256(canonical(value).encode()).hexdigest()


def encode_cursor(scope, position):
    return base64.urlsafe_b64encode(canonical([scope, position]).encode()).decode().rstrip("=")


def decode_cursor(cursor, scope, *, type_=str):
    if not cursor:
        return None
    try:
        if len(cursor) > 512:
            raise ValueError
        actual_scope, position = json.loads(
            base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        )
        if actual_scope != scope or type(position) is not type_:
            raise ValueError
        return position
    except (ValueError, TypeError, UnicodeError, binascii.Error) as exc:
        raise ApiError(422, "INVALID_CURSOR", "The cursor is invalid for this query.") from exc


async def ensure_indexes(db):
    await db.users.create_index("email_key", unique=True)
    await db.auth_sessions.create_index("public_id", unique=True)
    await db.auth_sessions.create_index([("owner_id", ASCENDING), ("created_at", DESCENDING)])
    await db.auth_sessions.create_index("expires_at", expireAfterSeconds=0)
    for name in ("maps", "agent_presets", "debate_sessions", "benchmark_runs"):
        await db[name].create_index(
            [("owner_id", ASCENDING), ("created_at", DESCENDING), ("_id", DESCENDING)]
        )
    for name in ("debate_sessions", "benchmark_runs"):
        await db[name].create_index([("status", ASCENDING), ("updated_at", ASCENDING)])
    await db.map_revisions.create_index(
        [("owner_id", ASCENDING), ("resource_id", ASCENDING), ("revision", ASCENDING)], unique=True
    )
    for name in ("debate_events", "candidate_evidence", "archive_result_parts", "benchmark_trials"):
        await db[name].create_index(
            [
                ("owner_id", ASCENDING),
                ("session_id", ASCENDING),
                ("archive_id", ASCENDING),
                ("sequence", ASCENDING),
            ],
            unique=True,
        )
    for name, field in (("debate_events", "cursor"), ("candidate_evidence", "item_key")):
        await db[name].create_index(
            [
                ("owner_id", ASCENDING),
                ("session_id", ASCENDING),
                ("archive_id", ASCENDING),
                (field, ASCENDING),
            ],
            unique=True,
        )
    await db.debate_events.create_index(
        [
            ("owner_id", ASCENDING),
            ("session_id", ASCENDING),
            ("archive_id", ASCENDING),
            ("event_id", ASCENDING),
        ],
        unique=True,
    )


def missing():
    return ApiError(404, "NOT_FOUND", "Resource was not found.")


async def owned(collection, resource_id, owner_id):
    result = await collection.find_one({"_id": resource_id, "owner_id": owner_id, "deleted": False})
    if result is None:
        raise missing()
    return result


async def get_map_revision(db, resource, user_id, revision=None):
    row = await owned(db.maps, resource, user_id)
    if revision is None or revision == row["revision"]:
        return row
    if revision > row["revision"]:
        raise missing()
    prior = await db.map_revisions.find_one(
        {
            "resource_id": resource,
            "owner_id": user_id,
            "revision": revision,
        }
    )
    if prior is None:
        raise missing()
    return {**row, **prior["snapshot"]}


async def page(collection, owner_id, scope, cursor, limit, *, filters=None, projection=None):
    query = {"owner_id": owner_id, "deleted": False, **(filters or {})}
    marker = decode_cursor(cursor, scope, type_=list)
    if marker is not None:
        try:
            stamp, resource = marker
            stamp = datetime.fromisoformat(stamp)
            if stamp.tzinfo is None or type(resource) is not str:
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise ApiError(422, "INVALID_CURSOR", "The cursor is invalid for this query.") from exc
        query["$or"] = [
            {"created_at": {"$lt": stamp}},
            {"created_at": stamp, "_id": {"$lt": resource}},
        ]
    order = [("created_at", DESCENDING), ("_id", DESCENDING)]
    rows = await collection.find(query, projection).sort(order).limit(limit + 1).to_list()
    if len(rows) <= limit:
        return rows, None
    last = rows[limit - 1]
    return rows[:limit], encode_cursor(scope, [last["created_at"].isoformat(), last["_id"]])


class ResourceName(RoboBaseModel):
    name: str = Field(min_length=1, max_length=100)


def resource_id(owner_id, action, key):
    # The durable creation identity survives Redis retention.
    return checksum([owner_id, action, key])


async def insert_creation(collection, document, request_hash):
    document["request_hash"] = request_hash
    try:
        await collection.insert_one(document)
        return document
    except DuplicateKeyError as exc:
        previous = await collection.find_one(
            {
                "_id": document["_id"],
                "owner_id": document["owner_id"],
            }
        )
        if previous is None or previous["request_hash"] != request_hash:
            raise ApiError(
                409, "IDEMPOTENCY_CONFLICT", "This key already has a different request."
            ) from exc
        return previous
