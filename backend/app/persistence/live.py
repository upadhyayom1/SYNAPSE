"""Redis lifecycle, fenced leases, event publishing and atomic snapshots."""

import json
from collections.abc import Awaitable, Callable
from uuid import uuid4

from redis.exceptions import WatchError

from app.api.errors import ApiError
from app.repositories.platform import canonical, checksum
from app.schemas.common import utc_now
from app.schemas.events import DebateEvent, DebateEventType

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}
ARCHIVING = {"FINALIZING", "ARCHIVE_PENDING"}
MAX_EVENTS = 5000
MAX_EVENT_BYTES = 524288

_APPEND = """
local cursor = redis.call('XADD', KEYS[2], '*', 'event', ARGV[1])
redis.call('HSET', KEYS[3], ARGV[2], ARGV[3] .. '|' .. cursor)
redis.call('HSET', KEYS[1], 'cursor', cursor)
redis.call('HINCRBY', KEYS[1], 'event_count', 1)
return cursor
"""


class FenceLost(RuntimeError):
    """An execution no longer owns the live lease."""


class IntegrityError(RuntimeError):
    """A stable identity was used for conflicting immutable content."""


def conflict(state):
    return ApiError(
        409,
        "STATE_CONFLICT",
        "The run changed or the command is unavailable.",
        details={"status": state["status"], "stateVersion": int(state["version"])},
    )


class LiveStore:
    def __init__(self, cache, settings):
        self.redis = cache
        self.settings = settings
        self.prefix = settings.platform_namespace

    def key(self, kind, sid, suffix):
        return f"{self.prefix}:{kind}:{{{sid}}}:{suffix}"

    @property
    def active(self):
        return f"{self.prefix}:active"

    def quota_key(self, owner, kind):
        return f"{self.prefix}:quota:{kind}:{owner}"

    def queue(self, kind):
        return f"{self.prefix}:queue:{kind}"

    def health(self, kind):
        return f"{self.prefix}:worker:{kind}"

    async def transaction[T](self, keys, operation: Callable[..., Awaitable[T]]) -> T:
        for _ in range(20):
            try:
                async with self.redis.pipeline(transaction=True) as pipe:
                    await pipe.watch(*keys)
                    return await operation(pipe)
            except WatchError:
                continue
        raise ApiError(503, "REDIS_CONTENTION", "Live state is busy. Retry the request.")

    async def state(self, kind, sid):
        return await self.redis.hgetall(self.key(kind, sid, "state"))

    def lifecycle(self, sid, state, event_type, logical_key, payload):
        return DebateEvent(
            event_id=f"platform_{checksum([sid, logical_key])[:32]}",
            session_id=sid,
            attempt=1,
            environment_revision=int(state["revision"]),
            type=event_type,
            payload=payload,
        )

    def append(self, pipe, kind, sid, event, payload_hash=None):
        value = event.model_dump(mode="json", by_alias=True)
        pipe.eval(
            _APPEND,
            3,
            self.key(kind, sid, "state"),
            self.key(kind, sid, "events"),
            self.key(kind, sid, "dedup"),
            canonical(value),
            event.event_id,
            payload_hash or checksum(value),
        )

    async def initialize(self, kind, sid, owner, revision):
        state_key = self.key(kind, sid, "state")

        async def initialize(pipe):
            if existing := await pipe.hgetall(state_key):
                return existing
            state = {
                "owner": owner,
                "revision": revision,
                "version": 1,
                "status": "CREATED",
                "round": 0,
                "fence": 0,
                "generation": 0,
                "phase": "created",
            }
            pipe.multi()
            pipe.hset(state_key, mapping=state)
            self.append(
                pipe,
                kind,
                sid,
                self.lifecycle(
                    sid,
                    state,
                    "session.created",
                    "created",
                    {"status": "CREATED", "stateVersion": 1},
                ),
            )
            await pipe.execute()
            return await self.state(kind, sid)

        return await self.transaction([state_key], initialize)

    async def command(self, kind, sid, owner, action, expected, request_key, intervention=None):
        state_key = self.key(kind, sid, "state")
        commands = self.key(kind, sid, "commands")
        quota_key = self.quota_key(owner, kind)
        logical_action = intervention["type"] if intervention else action
        command_id = checksum([sid, logical_action, request_key])[:40]
        request_hash = checksum([expected, intervention])
        allowed = {
            "start": {"CREATED"},
            "resume": {"PAUSED"},
            "pause": {"RUNNING"},
            "cancel": {"CREATED", "RUNNING", "QUEUED", "PAUSING", "PAUSED"},
            "intervention": {"RUNNING", "PAUSING", "PAUSED"},
        }
        transitions = {
            "start": "QUEUED",
            "resume": "QUEUED",
            "pause": "PAUSING",
            "cancel": "CANCELLING",
        }

        async def mutate(pipe):
            state = await pipe.hgetall(state_key)
            if not state or state["owner"] != owner:
                raise ApiError(409, "STATE_UNAVAILABLE", "This run has no available live state.")
            if previous := await pipe.hget(commands, command_id):
                saved_hash, receipt = json.loads(previous)
                if saved_hash != request_hash:
                    raise ApiError(409, "IDEMPOTENCY_CONFLICT", "This key has a different command.")
                return receipt
            status = state["status"]
            if status not in allowed[action] or expected != int(state["version"]):
                raise conflict(state)
            admitted = action == "start"
            if admitted:
                maximum = (
                    self.settings.max_active_debates_per_owner
                    if kind == "debate"
                    else self.settings.max_active_benchmarks_per_owner
                )
                if (
                    await pipe.scard(quota_key) >= maximum
                    or await pipe.zcard(self.active) >= self.settings.max_active_jobs
                ):
                    raise ApiError(
                        429,
                        "ACTIVE_JOB_LIMIT",
                        "Active run limit reached.",
                        headers={"Retry-After": "5"},
                    )
            if (
                action == "cancel"
                and status == "CREATED"
                and (await pipe.zcard(self.active) >= self.settings.max_active_jobs)
            ):
                raise ApiError(
                    429,
                    "ACTIVE_JOB_LIMIT",
                    "Archive queue is at capacity.",
                    headers={"Retry-After": "5"},
                )
            if await pipe.hlen(commands) >= 128:
                raise ApiError(429, "COMMAND_LIMIT", "Run command limit reached.")
            new_status = transitions.get(action, status)
            version = int(state["version"]) + 1
            schedule = action in {"start", "resume"} or (
                action == "cancel" and status in {"CREATED", "PAUSED"}
            )
            job_id = state.get("job_id")
            generation = int(state["generation"]) + int(schedule)
            if schedule:
                job_id = f"{self.prefix}:{kind}:{sid}:{generation}"
            receipt = {
                "sessionId": sid,
                "status": new_status,
                "stateVersion": version,
                "commandId": command_id,
                "jobId": job_id,
                "attempt": 1,
            }
            changes = {"version": version, "status": new_status, "generation": generation}
            if schedule:
                changes["job_id"] = job_id
            if action == "resume" or (action == "cancel" and status == "PAUSED"):
                changes["resume"] = 1
            if action == "cancel" and status in {"CREATED", "QUEUED"} and not state.get("started"):
                changes["cancel_before_run"] = 1
            if action == "intervention" and int(state.get("intervention_count", 0)) >= 16:
                raise ApiError(429, "INTERVENTION_LIMIT", "Run intervention limit reached.")
            if action == "intervention":
                changes["intervention_count"] = int(state.get("intervention_count", 0)) + 1
            pipe.multi()
            pipe.hset(state_key, mapping=changes)
            pipe.hset(commands, command_id, canonical([request_hash, receipt]))
            if admitted:
                pipe.sadd(quota_key, sid)
            if schedule:
                pipe.zadd(self.active, {f"{kind}:{sid}": utc_now().timestamp()})
            if intervention:
                pipe.hset(
                    self.key(kind, sid, "interventions"),
                    command_id,
                    canonical({**intervention, "created_at": utc_now().isoformat()}),
                )
            self.append(
                pipe,
                kind,
                sid,
                self.lifecycle(sid, state, "execution.command_accepted", command_id, receipt),
            )
            await pipe.execute()
            return receipt

        return await self.transaction([state_key, commands, quota_key, self.active], mutate)

    async def claim(self, kind, sid, job_id):
        state_key = self.key(kind, sid, "state")
        lease = self.key(kind, sid, "lease")

        async def acquire(pipe):
            state = await pipe.hgetall(state_key)
            if not state or state.get("job_id") != job_id or await pipe.exists(lease):
                return None
            if state["status"] not in {"QUEUED", "CANCELLING", "RUNNING", "PAUSING", *ARCHIVING}:
                return None
            status = state["status"]
            crashed = status in {"RUNNING", "PAUSING"} or (
                status == "CANCELLING"
                and state.get("started") == "1"
                and state.get("cancel_before_run") != "1"
                and state.get("checkpoint_paused") != "1"
            )
            fence = f"{int(state['fence']) + 1}:{uuid4().hex}"
            new_status = "RUNNING" if status == "QUEUED" else status
            updates = {
                "fence": int(state["fence"]) + 1,
                "status": new_status,
                "version": int(state["version"]) + (status not in ARCHIVING),
                "started": 1,
                "checkpoint_paused": 0,
            }
            now = utc_now().timestamp()
            queued_at = await pipe.zscore(self.active, f"{kind}:{sid}")
            pipe.multi()
            pipe.set(lease, fence, ex=self.settings.lease_ttl_s)
            pipe.zadd(self.active, {f"{kind}:{sid}": now})
            pipe.hset(state_key, mapping=updates)
            if status not in ARCHIVING:
                self.append(
                    pipe,
                    kind,
                    sid,
                    self.lifecycle(
                        sid,
                        state,
                        "execution.claimed",
                        fence.split(":")[0],
                        {
                            "stateVersion": updates["version"],
                            "status": new_status,
                            "recovered": crashed,
                            "queueDelayMs": (
                                max(0, round((now - float(queued_at)) * 1000, 2))
                                if status == "QUEUED" and queued_at is not None
                                else None
                            ),
                        },
                    ),
                )
            await pipe.execute()
            return fence, state, crashed

        return await self.transaction([state_key, lease], acquire)

    async def restore_lost(self, kind, row):
        """Recover an acknowledged Mongo milestone after irrecoverable Redis state loss."""
        sid = row["_id"]
        state_key = self.key(kind, sid, "state")
        stream = self.key(kind, sid, "events")
        lease = self.key(kind, sid, "lease")
        job = f"{self.prefix}:{kind}:{sid}:lost:{uuid4().hex}"

        async def restore(pipe):
            if await pipe.exists(state_key, lease):
                return None
            count = await pipe.xlen(stream)
            state = {
                "owner": row["owner_id"],
                "revision": row["revision"],
                "version": row["milestone_version"] + 1,
                "status": "RUNNING",
                "round": 0,
                "fence": 0,
                "generation": 0,
                "phase": "recovering",
                "live_state_lost": 1,
                "job_id": job,
                "event_count": count,
            }
            pipe.multi()
            pipe.hset(state_key, mapping=state)
            pipe.zadd(self.active, {f"{kind}:{sid}": utc_now().timestamp()})
            pipe.sadd(self.quota_key(row["owner_id"], kind), sid)
            self.append(
                pipe,
                kind,
                sid,
                self.lifecycle(
                    sid,
                    state,
                    "execution.recovered_incomplete",
                    "live-state-lost",
                    {"status": "RUNNING", "stateVersion": state["version"]},
                ),
            )
            await pipe.execute()
            return job

        return await self.transaction([state_key, stream, lease], restore)

    async def recovery_intent(self, kind, sid, state):
        """Replace a stranded ARQ dispatch after a worker lease expires."""
        state_key = self.key(kind, sid, "state")
        lease = self.key(kind, sid, "lease")
        member = f"{kind}:{sid}"

        async def rotate(pipe):
            current = await pipe.hgetall(state_key)
            age = utc_now().timestamp() - float(await pipe.zscore(self.active, member) or 0)
            if (
                not current
                or current.get("job_id") != state["job_id"]
                or current["status"] in TERMINAL | {"CREATED", "QUEUED", "PAUSED"}
                or age < self.settings.lease_ttl_s
                or await pipe.exists(lease)
            ):
                return None
            generation = int(current["generation"]) + 1
            job = f"{self.prefix}:{kind}:{sid}:{generation}"
            pipe.multi()
            pipe.hset(state_key, mapping={"job_id": job, "generation": generation})
            pipe.zadd(self.active, {member: utc_now().timestamp()})
            await pipe.execute()
            return job

        return await self.transaction([state_key, lease, self.active], rotate)

    async def heartbeat(self, kind, sid, fence):
        lease = self.key(kind, sid, "lease")
        renewed = await self.redis.eval(
            """
            if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
            return redis.call('EXPIRE', KEYS[1], ARGV[2])
        """,
            1,
            lease,
            fence,
            self.settings.lease_ttl_s,
        )
        if not renewed:
            raise FenceLost(sid)

    async def release(self, kind, sid, fence):
        await self.redis.eval(
            """
            if redis.call('GET', KEYS[1]) == ARGV[1] then
                return redis.call('DEL', KEYS[1])
            end
            return 0
        """,
            1,
            self.key(kind, sid, "lease"),
            fence,
        )

    async def fenced[T](
        self, kind, sid, fence, operation: Callable[..., Awaitable[T]], *extra_keys
    ) -> T:
        state_key = self.key(kind, sid, "state")
        lease = self.key(kind, sid, "lease")

        async def execute(pipe):
            if await pipe.get(lease) != fence:
                raise FenceLost(sid)
            state = await pipe.hgetall(state_key)
            return await operation(pipe, state_key, lease, state)

        return await self.transaction([state_key, lease, *extra_keys], execute)

    async def publish(self, kind, sid, fence, event):
        if event.v != 1 or event.type not in DebateEventType._value2member_map_:
            raise IntegrityError("Unsupported engine event type or version.")
        document = event.model_dump(mode="json", by_alias=True)
        stored = canonical(document)
        if len(stored.encode()) > MAX_EVENT_BYTES:
            raise IntegrityError("Event exceeds the configured event size.")
        fingerprint = checksum({k: v for k, v in document.items() if k != "timestamp"})
        dedup = self.key(kind, sid, "dedup")

        async def push(pipe, state_key, lease, state):
            expected_session = (
                event.session_id == sid
                if kind == "debate"
                else (event.session_id.startswith(f"bench_{sid}_"))
            )
            if (
                not expected_session
                or event.attempt != 1
                or (kind == "debate" and event.environment_revision != int(state["revision"]))
            ):
                raise IntegrityError("Event does not belong to this run.")
            if state["status"] in TERMINAL | ARCHIVING:
                raise IntegrityError("Run event range is frozen.")
            if prior := await pipe.hget(dedup, event.event_id):
                old, cursor = prior.split("|", 1)
                if old != fingerprint:
                    raise IntegrityError("Logical event identity conflicts with stored event.")
                return cursor
            if int(state["event_count"]) >= MAX_EVENTS:
                raise IntegrityError("Canonical event budget exceeded.")
            updates = {"round": max(int(state["round"]), event.round)}
            if phase := event.payload.get("phase"):
                updates["phase"] = str(phase)[:80]
            candidate_id = event.payload.get("candidateId")
            evidence_id = event.payload.get("evidenceId")
            if (
                kind == "debate"
                and event.type in {"path.generated", "path.verified"}
                and candidate_id
            ):
                summaries = json.loads(state.get("candidate_summaries", "{}"))
                summary = summaries.get(candidate_id, {})
                summaries[candidate_id] = {
                    **summary,
                    **{
                        key: event.payload[key]
                        for key in (
                            "candidateId",
                            "status",
                            "revision",
                            "parentCandidateId",
                            "algorithm",
                            "path",
                            "evidenceId",
                            "valid",
                            "metrics",
                            "violations",
                        )
                        if key in event.payload
                    },
                    "agentId": event.agent_id,
                }
                updates["candidate_summaries"] = canonical(summaries)
            if event.type in {"argument.completed", "rebuttal.completed", "challenge.created"}:
                recent = json.loads(state.get("recent_messages", "[]"))
                recent.append(
                    {
                        "eventId": event.event_id,
                        "type": event.type,
                        "agentId": event.agent_id,
                        "round": event.round,
                    }
                )
                updates["recent_messages"] = canonical(recent[-20:])
                updates["message_count"] = int(state.get("message_count", 0)) + 1
            if event.type == "judge.verdict":
                updates["verdict"] = canonical(event.payload)
            pipe.multi()
            pipe.hset(state_key, mapping=updates)
            if (
                kind == "debate"
                and event.type in {"path.generated", "path.verified"}
                and candidate_id
            ):
                pipe.hset(self.key(kind, sid, "candidates"), f"{candidate_id}:{event.type}", stored)
                if evidence_id:
                    pipe.hset(self.key(kind, sid, "evidence"), evidence_id, stored)
            self.append(pipe, kind, sid, event, fingerprint)
            return (await pipe.execute())[-1]

        return await self.fenced(kind, sid, fence, push, dedup)

    async def pause(self, kind, sid, fence, *, delivery_degraded=False):
        async def acknowledge(pipe, state_key, lease, state):
            if state["status"] != "PAUSING":
                return False
            version = int(state["version"]) + 1
            pipe.multi()
            pipe.hset(
                state_key,
                mapping={
                    "version": version,
                    "status": "PAUSED",
                    "checkpoint_paused": 1,
                    "delivery_degraded": int(
                        delivery_degraded or state.get("delivery_degraded") == "1"
                    ),
                },
            )
            pipe.delete(lease)
            self.append(
                pipe,
                kind,
                sid,
                self.lifecycle(
                    sid,
                    state,
                    "execution.paused",
                    f"pause:{version}",
                    {"status": "PAUSED", "stateVersion": version},
                ),
            )
            await pipe.execute()
            return True

        return await self.fenced(kind, sid, fence, acknowledge)

    async def freeze(self, kind, sid, fence, result, status, error, complete, tokens=None):
        frozen_key = self.key(kind, sid, "frozen")

        async def freeze(pipe, state_key, lease, state):
            if state["status"] in ARCHIVING:
                return
            version = int(state["version"]) + 1
            event = self.lifecycle(
                sid,
                state,
                "archive.finalizing",
                "finalizing",
                {
                    "status": "FINALIZING",
                    "stateVersion": version,
                },
            )
            # The terminal notification is intentionally outside the frozen canonical range.
            frozen = {
                "result": result,
                "terminal": status,
                "error": error,
                "trace_complete": complete and state.get("delivery_degraded") != "1",
                "tokens": tokens,
                "archive_id": checksum([kind, sid, fence, state["cursor"]]),
                "cursor": state["cursor"],
                "event_count": int(state["event_count"]),
                "frozen_at": utc_now().isoformat(),
                "version": version,
            }
            pipe.multi()
            pipe.set(frozen_key, canonical(frozen))
            pipe.hset(state_key, mapping={"status": "FINALIZING", "version": version})
            self.append(pipe, kind, sid, event)
            await pipe.execute()

        return await self.fenced(kind, sid, fence, freeze, frozen_key)

    async def pending(self, kind, sid, fence):
        async def pending(pipe, state_key, lease, state):
            if state["status"] != "FINALIZING":
                return
            version = int(state["version"]) + 1
            pipe.multi()
            pipe.hset(state_key, mapping={"status": "ARCHIVE_PENDING", "version": version})
            self.append(
                pipe,
                kind,
                sid,
                self.lifecycle(
                    sid,
                    state,
                    "archive.pending",
                    "pending",
                    {"status": "ARCHIVE_PENDING", "stateVersion": version},
                ),
            )
            await pipe.execute()

        return await self.fenced(kind, sid, fence, pending)

    async def terminal(self, kind, sid, fence, manifest):
        async def commit(pipe, state_key, lease, state):
            if state["status"] in TERMINAL:
                return
            if state["status"] not in ARCHIVING:
                raise IntegrityError("Run has no frozen archive.")
            version = manifest["state_version"]
            terminal_status = manifest["status"]
            event = self.lifecycle(
                sid,
                state,
                f"{kind}.{terminal_status.lower()}",
                "terminal",
                {
                    "status": terminal_status,
                    "stateVersion": version,
                    "archiveStatus": "COMMITTED",
                    "traceComplete": manifest["trace_complete"],
                    "errorCode": manifest["error"],
                },
            )
            pipe.multi()
            self.append(pipe, kind, sid, event)
            pipe.hset(
                state_key,
                mapping={
                    "status": terminal_status,
                    "version": version,
                    "trace_complete": int(manifest["trace_complete"]),
                },
            )
            pipe.zrem(self.active, f"{kind}:{sid}")
            pipe.srem(self.quota_key(state["owner"], kind), sid)
            for suffix in (
                "state",
                "events",
                "dedup",
                "commands",
                "frozen",
                "interventions",
                "checkpoints",
                "candidates",
                "evidence",
            ):
                pipe.expire(self.key(kind, sid, suffix), self.settings.hot_state_retention_s)
            pipe.delete(lease)
            await pipe.execute()

        return await self.fenced(kind, sid, fence, commit)
