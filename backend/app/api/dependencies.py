"""Shared HTTP dependencies and bounded request admission."""

from hashlib import sha256
from typing import Annotated

from fastapi import Depends, Request
from pymongo.asynchronous.database import AsyncDatabase
from redis.asyncio import Redis

from app.api.errors import ApiError
from app.core.config import Settings
from app.database.mongodb import get_mongo_database
from app.database.redis import get_redis_client

Mongo = Annotated[AsyncDatabase, Depends(get_mongo_database)]
Cache = Annotated[Redis, Depends(get_redis_client)]


def settings_for(request: Request) -> Settings:
    return request.app.state.settings


Config = Annotated[Settings, Depends(settings_for)]

_RATE = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


async def rate_limit(cache, settings, action, subject, limit, window=60):
    digest = sha256(subject.encode()).hexdigest()
    key = f"{settings.platform_namespace}:rate:{action}:{digest}"
    if await cache.eval(_RATE, 1, key, window) > limit:
        raise ApiError(
            429,
            "RATE_LIMIT",
            "Request limit reached.",
            headers={
                "Retry-After": str(window),
            },
        )
