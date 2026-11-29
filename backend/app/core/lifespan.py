"""Application lifespan context manager for infrastructure initialization and shutdown."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

try:
    from pymongo import AsyncMongoClient
except ImportError:  # pragma: no cover

    class AsyncMongoClient:  # type: ignore
        pass


try:
    from redis.asyncio import ConnectionPool, Redis
except ImportError:  # pragma: no cover

    class ConnectionPool:  # type: ignore
        pass

    class Redis:  # type: ignore
        pass


from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.database.mongodb import (
    close_mongodb_client,
    create_mongodb_client,
    get_mongodb_database,
    verify_mongodb_connection,
)
from app.database.redis import (
    close_redis_client,
    create_redis_client,
    create_redis_pool,
    verify_redis_connection,
)
from app.repositories.platform import ensure_indexes
from app.streaming.sse import StreamSlots
from app.workers.queue import queue_client

logger = logging.getLogger(__name__)


async def _cleanup_clients(
    redis_client: Redis | None,
    redis_pool: ConnectionPool | None,
    mongodb_client: AsyncMongoClient[dict[str, Any]] | None,
) -> None:
    """Close any initialized infrastructure clients in reverse startup order."""
    if redis_client is not None:
        await close_redis_client(redis_client, redis_pool)
    elif redis_pool is not None:
        await redis_pool.aclose()

    if mongodb_client is not None:
        await close_mongodb_client(mongodb_client)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize required infrastructure on startup and close cleanly on shutdown."""
    settings: Settings = getattr(app.state, "settings", None) or get_settings()
    app.state.settings = settings
    app.state.ready = False
    app.state.mongodb_client = None
    app.state.mongodb_database = None
    app.state.redis_pool = None
    app.state.redis_client = None

    configure_logging(settings.log_level)
    logger.info(
        "Starting %s v%s (env=%s)",
        settings.app_title,
        settings.app_version,
        settings.app_env,
    )

    mongodb_client: AsyncMongoClient[dict[str, Any]] | None = None
    redis_pool: ConnectionPool | None = None
    redis_client: Redis | None = None

    queue = None
    sse_redis = None
    try:
        mongo_timeout_s = (
            max(
                settings.mongodb_connect_timeout_ms,
                settings.mongodb_server_selection_timeout_ms,
            )
            / 1000.0
        )
        logger.info(
            "Initializing MongoDB client for %s (db=%s)",
            settings.safe_mongodb_target,
            settings.mongodb_database,
        )
        mongodb_client = create_mongodb_client(settings)
        if not await verify_mongodb_connection(mongodb_client, timeout_s=mongo_timeout_s):
            logger.error(
                "MongoDB initialization failed for target %s (db=%s)",
                settings.safe_mongodb_target,
                settings.mongodb_database,
            )
            raise RuntimeError(f"MongoDB unavailable at {settings.safe_mongodb_target}")

        mongodb_database = get_mongodb_database(mongodb_client, settings.mongodb_database)
        logger.info(
            "MongoDB connection verified at %s (db=%s)",
            settings.safe_mongodb_target,
            settings.mongodb_database,
        )

        redis_timeout_s = max(
            settings.redis_connect_timeout_s,
            settings.redis_socket_timeout_s,
        )
        logger.info("Initializing Redis connection pool for %s", settings.safe_redis_target)
        redis_pool = create_redis_pool(settings)
        redis_client = create_redis_client(redis_pool)
        if not await verify_redis_connection(redis_client, timeout_s=redis_timeout_s):
            logger.error(
                "Redis initialization failed for target %s",
                settings.safe_redis_target,
            )
            raise RuntimeError(f"Redis unavailable at {settings.safe_redis_target}")

        logger.info("Redis connection verified at %s", settings.safe_redis_target)

        await ensure_indexes(mongodb_database)
        sse_pool = create_redis_pool(
            settings.model_copy(update={"redis_max_connections": settings.sse_max_connections})
        )
        sse_redis = create_redis_client(sse_pool)
        queue = queue_client(settings)
        app.state.sse_redis = sse_redis
        app.state.stream_slots = StreamSlots()
        app.state.queue = queue
        app.state.mongodb_client = mongodb_client
        app.state.mongodb_database = mongodb_database
        app.state.redis_pool = redis_pool
        app.state.redis_client = redis_client
        app.state.ready = True
        logger.info("%s startup complete; application is ready", settings.app_title)
    except BaseException:
        if queue is not None:
            await queue.aclose(close_connection_pool=True)
        if sse_redis is not None:
            await sse_redis.aclose(close_connection_pool=True)
        await _cleanup_clients(redis_client, redis_pool, mongodb_client)
        app.state.ready = False
        app.state.mongodb_client = None
        app.state.mongodb_database = None
        app.state.redis_pool = None
        app.state.redis_client = None
        raise

    try:
        yield
    finally:
        app.state.ready = False
        await queue.aclose(close_connection_pool=True)
        await sse_redis.aclose(close_connection_pool=True)
        await _cleanup_clients(
            app.state.redis_client,
            app.state.redis_pool,
            app.state.mongodb_client,
        )
        app.state.redis_client = None
        app.state.redis_pool = None
        app.state.mongodb_database = None
        app.state.mongodb_client = None
        logger.info("%s shutdown complete", settings.app_title)
