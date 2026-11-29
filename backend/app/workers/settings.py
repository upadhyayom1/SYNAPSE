"""ARQ worker entry points. Interactive and benchmark capacity are independent."""

from datetime import timedelta

from arq import cron

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.database.mongodb import create_mongodb_client, get_mongodb_database
from app.database.redis import close_redis_client, create_redis_client, create_redis_pool
from app.persistence.live import LiveStore
from app.repositories.platform import ensure_indexes
from app.workers.engine import ProductionEngine
from app.workers.jobs import execute_run, reconcile
from app.workers.queue import redis_settings

settings = get_settings()


async def startup(ctx, kind):
    configure_logging(settings.log_level)
    client = create_mongodb_client(settings)
    pool = create_redis_pool(settings)
    redis = create_redis_client(pool)
    try:
        db = get_mongodb_database(client, settings.mongodb_database)
        await ensure_indexes(db)
        await redis.ping()
    except BaseException:
        await close_redis_client(redis, pool)
        await client.close()
        raise
    ctx.update(
        kind=kind,
        db=db,
        mongo_client=client,
        store=LiveStore(redis, settings),
        redis_pool=pool,
        engine=ProductionEngine(settings),
    )


async def startup_debate(ctx):
    await startup(ctx, "debate")


async def startup_benchmark(ctx):
    await startup(ctx, "benchmark")


async def shutdown(ctx):
    await close_redis_client(ctx["store"].redis, ctx["redis_pool"])
    await ctx["mongo_client"].close()


class WorkerSettings:
    redis_settings = redis_settings(settings)
    queue_name = f"{settings.platform_namespace}:queue:debate"
    health_check_key = f"{settings.platform_namespace}:worker:debate"
    health_check_interval = 5
    functions = [execute_run]
    cron_jobs = [
        cron(
            reconcile,
            second={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            run_at_startup=True,
            timeout=15,
            unique=True,
        )
    ]
    max_jobs = settings.worker_max_jobs
    queue_read_limit = 4 * settings.max_active_jobs
    job_timeout = timedelta(seconds=settings.job_timeout_s)
    max_tries = 1
    retry_jobs = False
    keep_result = 0
    job_completion_wait = 10
    log_results = False
    on_startup = startup_debate
    on_shutdown = shutdown


class BenchmarkWorkerSettings:
    # ARQ reads the selected class dictionary directly and ignores inherited attributes.
    redis_settings = WorkerSettings.redis_settings
    health_check_interval = WorkerSettings.health_check_interval
    functions = WorkerSettings.functions
    job_timeout = WorkerSettings.job_timeout
    max_tries = WorkerSettings.max_tries
    retry_jobs = WorkerSettings.retry_jobs
    keep_result = WorkerSettings.keep_result
    job_completion_wait = WorkerSettings.job_completion_wait
    log_results = WorkerSettings.log_results
    on_shutdown = shutdown
    queue_name = f"{settings.platform_namespace}:queue:benchmark"
    health_check_key = f"{settings.platform_namespace}:worker:benchmark"
    cron_jobs = [
        cron(
            reconcile,
            name="reconcile_benchmark",
            second={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            run_at_startup=True,
            timeout=15,
            unique=True,
        )
    ]
    max_jobs = settings.benchmark_max_jobs
    queue_read_limit = WorkerSettings.queue_read_limit
    on_startup = startup_benchmark
