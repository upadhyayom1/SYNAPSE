"""Independent fenced execution, checkpointed controls, and archive recovery."""

import asyncio
import logging
from contextlib import suppress
from datetime import datetime

from pymongo.errors import PyMongoError

from app.agents.provider import ProviderError
from app.orchestration.graph import build_debate_graph
from app.orchestration.state import to_debate_result
from app.persistence.archive import collection_for, finalize_archive
from app.persistence.checkpoints import RedisCheckpointSaver
from app.persistence.live import ARCHIVING, TERMINAL, FenceLost, IntegrityError
from app.schemas.common import utc_now
from app.schemas.orchestration import DebateStatus, HumanInterventionRequest, StopReason
from app.workers.queue import enqueue

log = logging.getLogger(__name__)


class Sink:
    def __init__(self, store, kind, sid, fence):
        self.store, self.kind, self.sid, self.fence = store, kind, sid, fence
        self.failed = False

    async def publish(self, event):
        try:
            await self.store.publish(self.kind, self.sid, self.fence, event)
        except Exception:
            self.failed = True
            raise


class Control:
    def __init__(self, store, kind, sid, fence):
        self.store, self.kind, self.sid, self.fence = store, kind, sid, fence
        self.failed = False
        self.delivered = set()

    async def status(self):
        if await self.store.redis.get(self.store.key(self.kind, self.sid, "lease")) != self.fence:
            return "CANCELLING"
        return await self.store.redis.hget(self.store.key(self.kind, self.sid, "state"), "status")

    async def is_cancelled(self, session_id, attempt):
        return await self.status() == "CANCELLING"

    async def is_paused(self, session_id, attempt):
        return self.kind == "debate" and await self.status() == "PAUSING"

    async def wait_if_paused(self, session_id, attempt, timeout_s=None):
        async with asyncio.timeout(timeout_s or self.store.settings.job_timeout_s):
            while await self.is_paused(session_id, attempt):
                await asyncio.sleep(0.25)
        return not await self.is_cancelled(session_id, attempt)

    async def poll_interventions(self, session_id, attempt):
        if self.kind != "debate" or self.sid != session_id or attempt != 1:
            return []
        records = await self.store.redis.hgetall(
            self.store.key(self.kind, self.sid, "interventions")
        )
        requests = []
        for key, value in records.items():
            if key not in self.delivered:
                requests.append(HumanInterventionRequest.model_validate_json(value))
                self.delivered.add(key)
        return sorted(requests, key=lambda item: (item.created_at, item.intervention_id))


async def heartbeat(store, kind, sid, fence, worker_task):
    while True:
        await asyncio.sleep(store.settings.lease_ttl_s / 3)
        try:
            await store.heartbeat(kind, sid, fence)
        except Exception as exc:
            log.warning("Lease renewal failed run=%s error=%s", sid, type(exc).__name__)
            worker_task.cancel()
            return


async def recover_debate(saver, sid, error, *, cancelled=False):
    config = {"configurable": {"thread_id": sid}}
    snapshot = await build_debate_graph(checkpointer=saver).aget_state(config)
    if not snapshot.values:
        return None
    state = dict(snapshot.values)
    state["status"] = DebateStatus.CANCELLED.value if cancelled else DebateStatus.FAILED.value
    state["stop_reason"] = StopReason.CANCELLED.value if cancelled else StopReason.FATAL_ERROR.value
    completed_at = utc_now()
    started_at = datetime.fromisoformat(state["started_at"])
    state["completed_at"] = completed_at.isoformat()
    state["is_degraded"] = True
    state["event_delivery_degraded"] = True
    state["notes"] = [*state.get("notes", []), error]
    return to_debate_result(
        state,
        duration_ms=(completed_at - started_at).total_seconds() * 1000,
        checkpoint_thread_id=sid,
        resumable=False,
    )


async def execute_engine(ctx, kind, document, sid, fence, state, crashed):
    store = ctx["store"]
    sink = Sink(store, kind, sid, fence)
    control = Control(store, kind, sid, fence)
    engine = ctx["engine"]
    saver = RedisCheckpointSaver(store, sid, fence) if kind == "debate" else None
    if state.get("cancel_before_run") == "1":
        return None, "CANCELLED", "CANCELLED_BEFORE_EXECUTION", True
    if crashed:
        cancelled = state["status"] == "CANCELLING"
        if saver and state["status"] == "PAUSING":
            graph = build_debate_graph(checkpointer=saver)
            snapshot = await graph.aget_state({"configurable": {"thread_id": sid}})
            if snapshot.interrupts and await store.pause(kind, sid, fence):
                return None
        error = (
            "LIVE_STATE_LOST"
            if state.get("live_state_lost")
            else "EXECUTION_INTERRUPTED_OUTCOME_UNKNOWN"
        )
        partial = await recover_debate(saver, sid, error, cancelled=cancelled) if saver else None
        return partial, "CANCELLED" if cancelled else "FAILED", error, False
    try:
        async with asyncio.timeout(store.settings.job_timeout_s - 20):
            if kind == "benchmark":
                result = await engine.benchmark(document, sink, control)
                cancelled = await control.is_cancelled(sid, 1)
                return result, "CANCELLED" if cancelled else "COMPLETED", None, not sink.failed
            if state.get("resume") == "1":
                checkpoint = await saver.aget_tuple({"configurable": {"thread_id": sid}})
                for item in (checkpoint.checkpoint["channel_values"] if checkpoint else {}).get(
                    "interventions", []
                ):
                    if isinstance(item, dict) and (key := item.get("intervention_id")):
                        control.delivered.add(key)
            result = await engine.debate(
                document,
                sink,
                control,
                saver,
                resume=state.get("resume") == "1",
            )
            if result.resumable:
                if await store.pause(
                    kind,
                    sid,
                    fence,
                    delivery_degraded=result.event_delivery_degraded or sink.failed,
                ):
                    return None
                if await control.is_cancelled(sid, 1):
                    result = await engine.debate(document, sink, control, saver, resume=True)
                if result.resumable:
                    raise IntegrityError("Engine interrupted without a valid pause command.")
            status = {
                DebateStatus.CANCELLED: "CANCELLED",
                DebateStatus.FAILED: "FAILED",
                DebateStatus.COMPLETED: "COMPLETED",
                DebateStatus.COMPLETED_DEGRADED: "COMPLETED",
            }.get(result.status, "FAILED")
            return result, status, None, not (result.event_delivery_degraded or sink.failed)
    except ProviderError as exc:
        error = exc.code
    except TimeoutError:
        error = "EXECUTION_TIMEOUT"
    except Exception as exc:
        log.warning("Engine integration failed run=%s error=%s", sid, type(exc).__name__)
        error = "ENGINE_INTEGRATION_ERROR"
    partial = await recover_debate(saver, sid, error) if saver else None
    return partial, "FAILED", error, partial is None and error == "PROVIDER_NOT_CONFIGURED"


async def execute_run(ctx, kind, sid, job_id):
    store = ctx["store"]
    if kind != ctx["kind"]:
        raise IntegrityError("Job was dispatched to the wrong worker queue.")
    claim = await store.claim(kind, sid, job_id)
    if claim is None:
        return
    fence, state, crashed = claim
    task = asyncio.create_task(heartbeat(store, kind, sid, fence, asyncio.current_task()))
    try:
        db = ctx["db"]
        if state["status"] not in ARCHIVING:
            document = await db[collection_for(kind)].find_one(
                {
                    "_id": sid,
                    "owner_id": state["owner"],
                    "deleted": False,
                }
            )
            if document is None:
                raise IntegrityError("Missing run configuration.")
            outcome = await execute_engine(ctx, kind, document, sid, fence, state, crashed)
            if outcome is None:
                return
            result, status, error, complete = outcome
            value = result.model_dump(mode="json", by_alias=True) if result is not None else None
            tokens = (
                result.budget_ledger.consumed_total_tokens if result and kind == "debate" else None
            )
            await store.freeze(kind, sid, fence, value, status, error, complete, tokens)
        try:
            manifest = await finalize_archive(db, store, kind, sid, state["owner"], fence)
        except FenceLost:
            raise
        except Exception as exc:
            await store.pending(kind, sid, fence)
            log.warning("Archive pending run=%s error=%s", sid, type(exc).__name__)
            return
        await store.terminal(kind, sid, fence, manifest)
        log.info("Run archived run=%s status=%s", sid, manifest["status"])
    except FenceLost:
        log.warning("Ignored stale execution run=%s", sid)
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await store.release(kind, sid, fence)


async def reconcile(ctx):
    store = ctx["store"]
    kind = ctx["kind"]
    # Explicit bounded admission index, shared by competing reconcilers.
    members = await store.redis.zrange(store.active, 0, 2 * store.settings.max_active_jobs)
    scheduled = set(members)
    for member in members:
        indexed_kind, sid = member.split(":", 1)
        if indexed_kind != kind:
            continue
        state = await store.state(kind, sid)
        if not state or state["status"] in TERMINAL or state["status"] == "PAUSED":
            continue
        if not await store.redis.exists(store.key(kind, sid, "lease")):
            job_id = await store.recovery_intent(kind, sid, state) or state["job_id"]
            await enqueue(ctx["redis"], store, kind, sid, job_id)

    try:
        collection = ctx["db"][collection_for(kind)]
        durable = collection.find(
            {
                "archive": None,
                "deleted": False,
                "status": {"$in": ["QUEUED", "CANCELLING"]},
                "milestone_version": {"$exists": True},
            },
            {"_id": 1, "owner_id": 1, "revision": 1, "milestone_version": 1},
        )
        async for row in durable.sort("updated_at", 1).limit(2 * store.settings.max_active_jobs):
            sid = row["_id"]
            state = await store.state(kind, sid)
            if not state:
                job_id = await store.restore_lost(kind, row)
            elif f"{kind}:{sid}" not in scheduled and state["status"] not in TERMINAL | {"PAUSED"}:
                if not state.get("job_id"):
                    continue
                await store.redis.zadd(
                    store.active, {f"{kind}:{sid}": utc_now().timestamp()}, nx=True
                )
                job_id = state["job_id"]
            else:
                continue
            if job_id:
                await enqueue(ctx["redis"], store, kind, sid, job_id)
    except PyMongoError as exc:
        log.warning("Durable reconciliation deferred kind=%s error=%s", kind, type(exc).__name__)
