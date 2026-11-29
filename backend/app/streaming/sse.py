"""Authorized Redis Stream replay and bounded independent HTTP SSE readers."""

import json
import re
from collections import Counter
from time import monotonic

from pymongo.errors import PyMongoError
from redis.exceptions import RedisError
from sse_starlette import EventSourceResponse

from app.api.errors import ApiError
from app.auth.accounts import COOKIE, resolve_session
from app.persistence.archive import collection_for
from app.persistence.live import TERMINAL

_CURSOR = re.compile(r"(?:0|[1-9][0-9]{0,19})-(?:0|[1-9][0-9]{0,19})")
_TERMINAL_TYPES = {
    f"{kind}.{status}"
    for kind in ("debate", "benchmark")
    for status in ("completed", "failed", "cancelled")
}


def validate_cursor(value):
    if not _CURSOR.fullmatch(value) or any(int(part) >= 2**64 for part in value.split("-")):
        raise ApiError(422, "INVALID_CURSOR", "A valid Redis event cursor is required.")
    return value


class StreamSlots:
    def __init__(self):
        self.total = 0
        self.owners = Counter()

    def reserve(self, owner, settings):
        if (
            self.total >= settings.sse_max_connections
            or self.owners[owner] >= settings.sse_max_connections_per_owner
        ):
            raise ApiError(
                429,
                "STREAM_LIMIT",
                "Too many active stream connections.",
                headers={"Retry-After": "5"},
            )
        self.total += 1
        self.owners[owner] += 1

    def release(self, owner):
        self.total -= 1
        self.owners[owner] -= 1
        if not self.owners[owner]:
            del self.owners[owner]


async def stream_response(request, db, store, kind, row, after):
    sid = row["_id"]
    cursor = validate_cursor(request.headers.get("Last-Event-ID") or after or "0-0")
    state = await store.state(kind, sid)
    if not state:
        raise ApiError(409, "STREAM_RESET_REQUIRED", "Fetch state and archived replay.")
    key = store.key(kind, sid, "events")
    if cursor != "0-0" and not await store.redis.xrange(key, min=cursor, max=cursor, count=1):
        raise ApiError(
            409, "STREAM_RESET_REQUIRED", "Cursor unavailable. Refresh state and replay."
        )
    if state["cursor"] == cursor and state["status"] in TERMINAL:
        from fastapi import Response

        return Response(status_code=204)

    settings = store.settings
    slots = request.app.state.stream_slots
    slots.reserve(row["owner_id"], settings)
    reader = request.app.state.sse_redis
    token = request.cookies.get(COOKIE)
    stream_block = min(
        settings.sse_block_ms,
        int(settings.redis_socket_timeout_s * 800),
        settings.sse_auth_recheck_s * 1000,
    )

    class ReservedEventSource(EventSourceResponse):
        async def __call__(self, scope, receive, send):
            try:
                await super().__call__(scope, receive, send)
            finally:
                slots.release(row["owner_id"])

    async def frames():
        next_auth = 0.0
        position = cursor
        try:
            while True:
                if monotonic() >= next_auth:
                    identity = await resolve_session(db, token)
                    if not identity or identity[0]["_id"] != row["owner_id"]:
                        return
                    current = await db[collection_for(kind)].find_one(
                        {"_id": sid, "owner_id": row["owner_id"], "deleted": False},
                        {"_id": 1, "archive.committed_at": 1},
                    )
                    if current is None:
                        return
                    if current.get("archive"):
                        live = await store.state(kind, sid)
                        if not live or (
                            live["status"] not in TERMINAL
                            and not await store.redis.exists(store.key(kind, sid, "lease"))
                        ):
                            yield {"event": "stream.reset", "data": '{"reason":"history_required"}'}
                            return
                    next_auth = monotonic() + settings.sse_auth_recheck_s
                rows = await reader.xread({key: position}, count=8, block=max(1, stream_block))
                if not rows:
                    if not await reader.exists(key):
                        yield {"event": "stream.reset", "data": '{"reason":"history_required"}'}
                        return
                    continue
                for _, items in rows:
                    for redis_id, value in items:
                        if monotonic() >= next_auth:
                            break
                        event = json.loads(value["event"])
                        yield {"id": redis_id, "event": event["type"], "data": value["event"]}
                        position = redis_id
                        if event["type"] in _TERMINAL_TYPES:
                            return
        except (RedisError, PyMongoError, TimeoutError):
            return

    return ReservedEventSource(
        frames(),
        ping=settings.sse_heartbeat_s,
        send_timeout=10,
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
