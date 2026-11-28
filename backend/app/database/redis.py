"""Async Redis connection pooling and lifecycle helpers using redis.asyncio."""

import asyncio
import logging

from fastapi import Request
from redis.asyncio import ConnectionPool, Redis
from redis.exceptions import RedisError

from app.core.config import Settings

logger = logging.getLogger(__name__)


def create_redis_pool(settings: Settings) -> ConnectionPool:
    """Create a pooled async Redis connection pool from settings."""
    return ConnectionPool.from_url(
        settings.redis_url.get_secret_value(),
        max_connections=settings.redis_max_connections,
        socket_connect_timeout=settings.redis_connect_timeout_s,
        socket_timeout=settings.redis_socket_timeout_s,
        decode_responses=True,
    )


def create_redis_client(pool: ConnectionPool) -> Redis:
    """Create an async Redis client bound to the provided connection pool."""
    return Redis(connection_pool=pool)


async def verify_redis_connection(client: Redis, timeout_s: float) -> bool:
    """Verify Redis connectivity and authentication via PING."""
    try:
        result = await asyncio.wait_for(client.ping(), timeout=timeout_s)
    except (TimeoutError, RedisError, OSError) as exc:
        logger.warning("Redis ping failed: %s", type(exc).__name__)
        return False
    return bool(result)


async def close_redis_client(client: Redis, pool: ConnectionPool | None = None) -> None:
    """Close the Redis client and its owned connection pool cleanly."""
    await client.aclose(close_connection_pool=True)
    if pool is not None:
        await pool.aclose()


def get_redis_client(request: Request) -> Redis:
    """FastAPI dependency returning the application-scoped async Redis client."""
    client: Redis | None = getattr(request.app.state, "redis_client", None)
    if client is None:
        raise RuntimeError("Redis client has not been initialized.")
    return client
