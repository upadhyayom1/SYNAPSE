"""ARQ transport for recoverable, deterministic queue intents."""

from arq.connections import ArqRedis, RedisSettings
from redis.asyncio import ConnectionPool


def queue_client(settings):
    pool = ConnectionPool.from_url(
        settings.redis_url.get_secret_value(),
        decode_responses=False,
        max_connections=settings.redis_max_connections,
        socket_timeout=settings.redis_socket_timeout_s,
        socket_connect_timeout=settings.redis_connect_timeout_s,
    )
    return ArqRedis(connection_pool=pool)


def redis_settings(settings):
    return RedisSettings.from_dsn(settings.redis_url.get_secret_value())


async def enqueue(queue, store, kind, sid, job_id):
    return await queue.enqueue_job(
        "execute_run", kind, sid, job_id, _job_id=job_id, _queue_name=store.queue(kind)
    )
