"""Stage immutable archive documents and commit a verified manifest on standalone MongoDB."""

import json
from datetime import datetime
from hashlib import sha256

from pymongo import UpdateOne
from pymongo.errors import BulkWriteError

from app.api.errors import ApiError
from app.persistence.live import IntegrityError
from app.repositories.platform import canonical, checksum
from app.schemas.common import utc_now

BATCH_BYTES = 2_000_000
PART_CHARS = 180_000
MAX_RESULT_BYTES = 25_000_000


def collection_for(kind):
    return "debate_sessions" if kind == "debate" else "benchmark_runs"


def archive_scope(row):
    return {
        "session_id": row["_id"],
        "owner_id": row["owner_id"],
        "archive_id": row["archive"]["archive_id"],
    }


def record(scope, sequence, item, **fields):
    return {
        **scope,
        "sequence": sequence,
        "_id": checksum([scope, sequence, sorted(fields)]),
        "payload": canonical(item),
        "digest": checksum(item),
        **fields,
    }


def update_digest(digest, row):
    digest.update(
        canonical(
            [
                row["sequence"],
                row.get("cursor"),
                row.get("event_id"),
                row.get("item_key"),
                row["digest"],
            ]
        ).encode()
    )


async def stage(collection, scope, records):
    batch = []
    batch_size = 0
    count = 0
    expected = sha256()
    async for row in records:
        size = len(row["payload"].encode())
        if batch and batch_size + size > BATCH_BYTES:
            await immutable_bulk(collection, batch)
            batch = []
            batch_size = 0
        update_digest(expected, row)
        batch.append(row)
        count += 1
        batch_size += size
    if batch:
        await immutable_bulk(collection, batch)
    actual = sha256()
    actual_count = 0
    async for stored in collection.find(scope).sort("sequence", 1):
        if sha256(stored["payload"].encode()).hexdigest() != stored["digest"]:
            raise IntegrityError("Archive payload checksum mismatch.")
        update_digest(actual, stored)
        actual_count += 1
    if actual_count != count or actual.digest() != expected.digest():
        raise IntegrityError("Archive stage failed count or checksum verification.")
    return {"count": count, "checksum": expected.hexdigest()}


async def immutable_bulk(collection, rows):
    try:
        await collection.bulk_write(
            [
                UpdateOne(
                    {"_id": row["_id"], "digest": row["digest"]},
                    {"$setOnInsert": row},
                    upsert=True,
                )
                for row in rows
            ],
            ordered=True,
        )
    except BulkWriteError as exc:
        if any(details.get("code") == 11000 for details in exc.details.get("writeErrors", [])):
            raise IntegrityError("Archive record cannot overwrite immutable data.") from exc
        raise


async def events_to_archive(store, kind, sid, scope, limit_cursor):
    stream = store.key(kind, sid, "events")
    cursor = "-"
    sequence = 0
    while True:
        rows = await store.redis.xrange(stream, min=cursor, max=limit_cursor, count=32)
        if not rows:
            break
        for redis_id, value in rows:
            event = json.loads(value["event"])
            yield record(scope, sequence, event, cursor=redis_id, event_id=event["eventId"])
            sequence += 1
        cursor = f"({rows[-1][0]}"


async def finalize_archive(db, store, kind, sid, owner, fence):
    collection = db[collection_for(kind)]
    identity = {"_id": sid, "owner_id": owner}
    row = await collection.find_one(identity)
    if row is None:
        raise IntegrityError("Missing durable run metadata.")
    frozen_json = await store.redis.get(store.key(kind, sid, "frozen"))
    if not frozen_json:
        raise IntegrityError("Frozen archive is missing.")
    frozen = json.loads(frozen_json)
    if committed := row.get("archive"):
        if committed["archive_id"] != frozen["archive_id"]:
            raise IntegrityError("Committed archive identity mismatch.")
        return committed
    scope = {"session_id": sid, "owner_id": owner, "archive_id": frozen["archive_id"]}
    result = frozen["result"]
    body = canonical(result)
    if len(body.encode()) > MAX_RESULT_BYTES:
        raise IntegrityError("Run result exceeds the archive read limit.")

    async def parts():
        for seq, start in enumerate(range(0, len(body), PART_CHARS)):
            yield record(scope, seq, body[start : start + PART_CHARS])

    async def details():
        sequence = 0
        if kind == "benchmark":
            for item in (result or {}).get("runs", []):
                yield record(scope, sequence, item, item_key=item["runId"])
                sequence += 1
        else:
            for name in ("candidates", "evidence"):
                for key, item in sorted((result or {}).get(name, {}).items()):
                    yield record(scope, sequence, item, item_key=f"{name}:{key}")
                    sequence += 1

    events = await stage(
        db.debate_events,
        scope,
        events_to_archive(store, kind, sid, scope, frozen["cursor"]),
    )
    parts_info = await stage(db.archive_result_parts, scope, parts())
    detail_collection = db.benchmark_trials if kind == "benchmark" else db.candidate_evidence
    detail_info = await stage(detail_collection, scope, details())
    await store.heartbeat(kind, sid, fence)
    event_complete = events["count"] == frozen["event_count"]
    manifest = {
        "schema_version": 1,
        "archive_id": frozen["archive_id"],
        "status": frozen["terminal"],
        "committed_at": utc_now(),
        "frozen_at": datetime.fromisoformat(frozen["frozen_at"]),
        "cursor": frozen["cursor"],
        "state_version": frozen["version"] + 2,
        "trace_complete": frozen["trace_complete"] and event_complete,
        "events": events,
        "result": parts_info,
        "details": detail_info,
        "error": frozen["error"],
        "tokens": frozen["tokens"],
        "outcome": ((result or {}).get("verdict") or {}).get("outcome"),
        "result_checksum": checksum(result),
    }
    update = await collection.update_one(
        {**identity, "archive": None},
        {
            "$set": {
                "archive": manifest,
                "status": manifest["status"],
                "updated_at": manifest["committed_at"],
            }
        },
    )
    if not update.modified_count:
        row = await collection.find_one(identity)
        manifest = (row or {}).get("archive")
        if not manifest or manifest["archive_id"] != frozen["archive_id"]:
            raise IntegrityError("Another archive already committed.")
    return manifest


def require_archive(row):
    if not row.get("archive"):
        raise ApiError(409, "RESULT_NOT_READY", "The run has no committed archive yet.")
    return row["archive"]


async def read_result(db, row):
    manifest = require_archive(row)
    parts = []
    async for part in db.archive_result_parts.find(archive_scope(row)).sort("sequence", 1):
        parts.append(json.loads(part["payload"]))
    if len(parts) != manifest["result"]["count"]:
        raise IntegrityError("Committed result is missing archive parts.")
    result = json.loads("".join(parts))
    if checksum(result) != manifest["result_checksum"]:
        raise IntegrityError("Committed result checksum mismatch.")
    return result
