"""Actual HTTP, MongoDB, Redis and ARQ with explicitly injected deterministic models."""

import asyncio
import json
import os
import socket
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
import uvicorn
from arq.worker import Worker
from pymongo import AsyncMongoClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app.agents import AgentFactory, BoundedAgentRuntime, build_default_agent_configs
from app.core.config import Settings
from app.database.mongodb import create_mongodb_client
from app.database.redis import create_redis_client, create_redis_pool
from app.main import create_app
from app.persistence.live import FenceLost, IntegrityError, LiveStore
from app.schemas.agent import ModelProfile
from app.schemas.events import DebateEvent
from app.workers.engine import ProductionEngine, PublishingToolRegistry
from app.workers.jobs import execute_run, reconcile
from app.workers.queue import queue_client
from tests.fixtures.fake_runtime import FakeJudgeModel
from tests.integration.test_m1_m2_m3_langgraph_integration import DynamicPhaseFakeChatModel

pytestmark = pytest.mark.skipif(
    os.getenv("ROBODEBATE_RUN_PLATFORM_TESTS") != "1",
    reason="Opt-in test suite needs actual MongoDB and Redis.",
)
ORIGIN = "http://localhost:3000"
PASSWORD = "Platform test password 1!"
PREFIX = "/api/v1"


class FixtureEngine(ProductionEngine):
    def __init__(self, settings):
        super().__init__(settings)
        self.judge = FakeJudgeModel()
        self.entries = 0
        self.benchmark_entries = 0
        self.hold = False
        self.fixture_enabled = True
        self.at_proposal = asyncio.Event()
        self.release = asyncio.Event()
        self.agents = build_default_agent_configs(2, model_profile=ModelProfile())

    def check_profiles(self, agents, judge):
        if not self.fixture_enabled:
            return super().check_profiles(agents, judge)

    def runtime(self, nav, sink, *, concurrency_limit=None):
        overrides = {
            a.agent_id: DynamicPhaseFakeChatModel(
                agent_config=a,
                challenge_target_for_refine=None,
                concede_for_refinement_agent=None,
            )
            for a in self.agents
        }
        team = AgentFactory(self.settings).create_team(self.agents, primary_overrides=overrides)
        return BoundedAgentRuntime(
            navigation=nav,
            settings=self.settings,
            provider_overrides={a.agent_id: a.provider_client for a in team.agents},
            tool_registry=PublishingToolRegistry(sink),
            concurrency_limit=concurrency_limit,
        )

    async def debate(self, document, sink, control, saver, *, resume):
        self.entries += 1
        if self.hold and not resume:
            delegate = sink
            engine = self

            class GatedSink:
                async def publish(self, event):
                    await delegate.publish(event)
                    if event.type == "proposal.received" and not engine.at_proposal.is_set():
                        engine.at_proposal.set()
                        await engine.release.wait()

            sink = GatedSink()
        return await super().debate(document, sink, control, saver, resume=resume)

    async def benchmark(self, document, sink, control):
        self.benchmark_entries += 1
        result = await super().benchmark(document, sink, control)
        return result.model_copy(update={"is_synthetic_fixture": True})


@dataclass
class Platform:
    settings: Settings
    url: str
    db: object
    store: LiveStore
    engine: FixtureEngine

    @asynccontextmanager
    async def worker(self, kind="debate"):
        worker = Worker(
            [execute_run],
            burst=True,
            handle_signals=False,
            max_tries=1,
            keep_result=0,
            retry_jobs=False,
            queue_name=self.store.queue(kind),
            poll_delay=0.02,
            redis_pool=queue_client(self.settings),
            queue_read_limit=2,
            ctx={"db": self.db, "store": self.store, "engine": self.engine, "kind": kind},
        )
        try:
            yield worker
        finally:
            await worker.close()

    async def drain(self, kind="debate", *, repair=False):
        async with self.worker(kind) as worker:
            if repair:
                await reconcile({**worker.ctx, "redis": worker.pool})
            await worker.async_run()


@pytest_asyncio.fixture
async def platform():
    token = uuid4().hex[:16]
    settings = Settings(
        mongodb_database=f"robodebate_test_{token}",
        platform_namespace=f"robodebate-test:{token}",
        sse_auth_recheck_s=1,
        sse_block_ms=100,
        job_timeout_s=300,
        log_level="WARNING",
        groq_api_key=None,
        gemini_api_key=None,
        _env_file=None,
    )
    app = create_app(settings)
    engine = FixtureEngine(settings)
    mongo = create_mongodb_client(settings)
    cache = create_redis_client(create_redis_pool(settings))
    store = LiveStore(cache, settings)
    db = mongo[settings.mongodb_database]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        host, port = listener.getsockname()
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        task.result()
                        raise RuntimeError("API startup failed")
                    await asyncio.sleep(0.025)
            yield Platform(settings, f"http://{host}:{port}", db, store, engine)
        finally:
            engine.release.set()
            server.should_exit = True
            try:
                await task
            finally:
                async for key in cache.scan_iter(match=f"{store.prefix}:*"):
                    await cache.delete(key)
                for prefix in ("arq:job:", "arq:in-progress:", "arq:retry:", "arq:result:"):
                    async for key in cache.scan_iter(match=f"{prefix}{store.prefix}:*"):
                        await cache.delete(key)
                if settings.mongodb_database.startswith("robodebate_test_"):
                    await mongo.drop_database(settings.mongodb_database)
                await cache.aclose(close_connection_pool=True)
                await mongo.close()


def grid():
    return {"rows": 6, "cols": 8, "start": {"row": 0, "col": 0}, "goal": {"row": 0, "col": 7}}


def mission(revision=1):
    return {"environmentRevision": revision, "robotSpeedMps": 1.5, "turnDelayS": 0.5}


def debate_payload(engine, environment=None):
    return {
        "title": "Platform acceptance",
        "environment": environment or {"grid": grid(), "mission": mission()},
        "agents": [a.model_dump(mode="json", by_alias=True) for a in engine.agents],
        "budgets": {"maxRounds": 1, "maxDurationS": 50},
    }


async def register(client, name):
    response = await client.post(
        f"{PREFIX}/auth/register",
        json={
            "email": f"{name}@example.com",
            "password": PASSWORD,
            "displayName": name,
        },
    )
    assert response.status_code == 201, response.text
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=lax" in response.headers["set-cookie"]
    client.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    return response.json()


async def create(client, engine, *, environment=None, key="new-run"):
    response = await client.post(
        f"{PREFIX}/debates",
        json=debate_payload(engine, environment),
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return f"{PREFIX}/debates/{response.json()['sessionId']}"


async def control(client, base, action, version, key=None):
    response = await client.post(
        f"{base}/{action}",
        json={"expectedVersion": version},
        headers={"Idempotency-Key": key or action},
    )
    assert response.status_code == 202, response.text
    return response.json()


async def read_sse(client, base, *, position=None, until=None, ready=None, mark_delivery=None):
    headers = {"Last-Event-ID": position} if position else {}
    frames = []
    async with client.stream("GET", f"{base}/stream", headers=headers) as response:
        assert response.status_code == 200
        if ready:
            ready.set()
        frame = {}
        async for line in response.aiter_lines():
            if line.startswith("id:"):
                frame["cursor"] = line.removeprefix("id:").strip()
            if line.startswith("event:"):
                frame["type"] = line.removeprefix("event:").strip()
            if line.startswith("data:"):
                frame["data"] = json.loads(line.removeprefix("data:").strip())
            if not line and "type" in frame:
                frames.append(frame)
                if mark_delivery and frame["type"] == until:
                    mark_delivery(datetime.now(UTC), frame["data"])
                if frame["type"] == until:
                    break
                frame = {}
    return frames


@pytest.mark.asyncio
async def test_http_accounts_worker_events_archive_and_benchmark(platform, record_property):
    start_time = monotonic()
    async with (
        httpx.AsyncClient(base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15) as owner,
        httpx.AsyncClient(base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15) as other,
    ):
        identity = await register(owner, "owner")
        await register(other, "other")
        logged_out = await owner.post(f"{PREFIX}/auth/logout")
        assert logged_out.status_code == 204
        login = await owner.post(
            f"{PREFIX}/auth/login",
            json={
                "email": "owner@example.com",
                "password": PASSWORD,
            },
        )
        assert login.status_code == 200
        owner.headers["X-CSRF-Token"] = login.json()["csrfToken"]
        assert (await owner.get(f"{PREFIX}/auth/me")).json()["user"] == identity["user"]
        bad_origin = await owner.post(
            f"{PREFIX}/maps",
            json={"name": "Bad", "grid": grid()},
            headers={"Origin": "https://invalid.example", "Idempotency-Key": "blocked"},
        )
        assert bad_origin.status_code == 403
        created = await owner.post(
            f"{PREFIX}/maps",
            json={"name": "Owned", "grid": grid()},
            headers={"Idempotency-Key": "map"},
        )
        assert created.status_code == 201, created.text
        map_id = created.json()["id"]
        assert (await other.get(f"{PREFIX}/maps/{map_id}")).status_code == 404
        updated = await owner.put(
            f"{PREFIX}/maps/{map_id}",
            json={
                "name": "New name",
                "expectedRevision": 1,
                "grid": grid(),
            },
        )
        assert updated.json()["revision"] == 2
        assert (await owner.get(f"{PREFIX}/maps/{map_id}?revision=1")).json()["name"] == "Owned"

        environment = {"mapId": map_id, "mapRevision": 1, "mission": mission()}
        base = await create(owner, platform.engine, environment=environment)
        assert await create(owner, platform.engine, environment=environment) == base
        assert (await other.get(f"{base}/state")).status_code == 404
        assert (await other.get(f"{base}/stream")).status_code == 404
        assert (await other.get(f"{base}/export")).status_code == 404
        assert (await owner.get(f"{base}/results")).status_code == 409
        snapshot = (await owner.get(f"{base}/state")).json()
        ready = asyncio.Event()

        def mark_delivery(received, data):
            emitted = datetime.fromisoformat(data["timestamp"])
            record_property(
                "http_live_claim_lag_ms", round((received - emitted).total_seconds() * 1000, 2)
            )

        first = asyncio.create_task(
            read_sse(
                owner,
                base,
                position=snapshot["cursor"],
                until="execution.claimed",
                ready=ready,
                mark_delivery=mark_delivery,
            )
        )
        await asyncio.wait_for(ready.wait(), 5)
        receipt = await control(owner, base, "start", snapshot["stateVersion"])
        assert receipt == await control(owner, base, "start", snapshot["stateVersion"])
        mismatch = await owner.post(
            f"{base}/start", json={"expectedVersion": 2}, headers={"Idempotency-Key": "start"}
        )
        assert mismatch.status_code == 409
        await platform.drain()
        initial = await first
        claimed = initial[-1]["data"]
        assert claimed["payload"]["queueDelayMs"] >= 0
        archived = await owner.get(f"{base}/results")
        assert archived.status_code == 200, (await owner.get(f"{base}/state")).text
        resumed, second = await asyncio.gather(
            read_sse(owner, base, position=initial[-1]["cursor"]),
            read_sse(owner, base, position=initial[-1]["cursor"]),
        )
        assert resumed == second
        assert sum(frame["type"] == "proposal.received" for frame in resumed) == 2
        started_tools = {
            frame["data"]["payload"]["toolCallId"]
            for frame in resumed
            if frame["type"] == "tool.called"
        }
        completed_tools = {
            frame["data"]["payload"]["toolCallId"]
            for frame in resumed
            if frame["type"] == "tool.completed"
        }
        assert started_tools and started_tools == completed_tools
        assert any(frame["type"] == "rebuttal.completed" for frame in resumed)
        assert resumed[-1]["type"] == "debate.completed"
        result = (await owner.get(f"{base}/results")).json()
        assert result["status"] == "COMPLETED" and result["traceComplete"], result
        assert result["result"]["rebuttalSatisfied"] and result["result"]["verdict"]
        winning = result["result"]["selectedCandidateId"]
        candidate = (await owner.get(f"{base}/candidates/{winning}")).json()["candidate"]
        assert candidate["verification"]["valid"]
        verdict_events = [
            frame["data"]["payload"] for frame in resumed if frame["type"] == "judge.verdict"
        ]
        assert verdict_events == [result["result"]["verdict"]]
        live_state = (await owner.get(f"{base}/state")).json()
        assert live_state["verdict"] == result["result"]["verdict"]
        winning_summary = next(
            c for c in live_state["candidateSummaries"] if c["candidateId"] == winning
        )
        assert winning_summary["path"] == candidate["path"] and winning_summary["valid"]
        assert (
            await owner.post(
                f"{base}/override",
                json={"candidateId": "invalid", "reason": "Test"},
                headers={"Idempotency-Key": "bad-choice"},
            )
        ).status_code == 422
        human = await owner.post(
            f"{base}/override",
            json={"candidateId": winning, "reason": "Test"},
            headers={"Idempotency-Key": "choice"},
        )
        assert human.status_code == 200, human.text
        csv_export = await owner.get(f"{base}/export?format=csv")
        assert csv_export.status_code == 200 and "rebuttal.completed" in csv_export.text
        json_export = await owner.get(f"{base}/export?format=json")
        assert json_export.json()["result"]["selectedCandidateId"] == winning
        simulation = await owner.post(
            f"{PREFIX}/navigation/simulate",
            json={
                "environment": environment,
                "path": candidate["path"],
            },
        )
        assert simulation.json()["verification"]["valid"], simulation.text
        record_property("http_debate_fixture_seconds", round(monotonic() - start_time, 3))
        samples = []
        for _ in range(20):
            started = monotonic()
            state = await owner.get(f"{base}/state")
            assert state.status_code == 200 and "Server-Timing" in state.headers
            samples.append((monotonic() - started) * 1000)
        record_property("http_state_p95_ms_20_requests", round(sorted(samples)[18], 2))

        page = (await owner.get(f"{base}/events", params={"limit": 3})).json()
        assert page["source"] == "mongo" and page["hasMore"]
        sid = base.rsplit("/", 1)[-1]
        async for key in platform.store.redis.scan_iter(
            match=f"{platform.store.prefix}:debate:{{{sid}}}:*"
        ):
            await platform.store.redis.delete(key)
        assert (await owner.get(f"{base}/state")).json()["source"] == "mongo"
        durable = (await owner.get(f"{base}/results")).json()
        assert (
            durable["result"] == result["result"]
            and durable["humanChoice"]["candidateId"] == winning
        )
        following = (
            await owner.get(f"{base}/events", params={"cursor": page["nextCursor"]})
        ).json()
        assert following["items"][0]["cursor"] != page["items"][-1]["cursor"]
        assert (await owner.get(f"{base}/stream")).status_code == 409

        scenario = debate_payload(platform.engine, environment)
        scenario["scenarioId"] = "aisle"
        scenario["singleAgent"] = scenario["agents"][0]
        brush = await owner.post(
            f"{PREFIX}/benchmarks",
            json={
                "title": "Three arms",
                "scenarios": [scenario],
            },
            headers={"Idempotency-Key": "three-arms"},
        )
        assert brush.status_code == 202, brush.text
        benchmark = f"{PREFIX}/benchmarks/{brush.json()['sessionId']}"
        await platform.drain("benchmark")
        trials = (await owner.get(f"{benchmark}/trials")).json()["items"]
        assert len(trials) == 3 and all(item["validCandidateFound"] for item in trials), trials
        assert all(item["status"] == "completed" for item in trials), trials
        assert (await read_sse(owner, benchmark))[-1]["type"] == "benchmark.completed"
        assert (await other.get(f"{benchmark}/trials")).status_code == 404


@pytest.mark.asyncio
async def test_checkpoint_resume_and_staged_archive_retry(platform, monkeypatch):
    platform.engine.hold = True
    async with httpx.AsyncClient(
        base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15
    ) as owner:
        await register(owner, "resume")
        base = await create(owner, platform.engine)
        await control(owner, base, "start", 1)
        first_worker = asyncio.create_task(platform.drain())
        try:
            await asyncio.wait_for(platform.engine.at_proposal.wait(), 10)
            snapshot = (await owner.get(f"{base}/state")).json()
            await control(owner, base, "pause", snapshot["stateVersion"])
        finally:
            platform.engine.release.set()
            await first_worker

        sid = base.rsplit("/", 1)[-1]
        paused = (await owner.get(f"{base}/state")).json()
        assert paused["status"] == "PAUSED", paused
        assert (
            await platform.store.redis.ttl(platform.store.key("debate", sid, "checkpoints")) == -1
        )
        assert not await platform.store.redis.exists(platform.store.key("debate", sid, "lease"))

        real_db = platform.db
        with socket.socket() as closed_endpoint:
            closed_endpoint.bind(("127.0.0.1", 0))
            port = closed_endpoint.getsockname()[1]
            failing_client = AsyncMongoClient(
                f"mongodb://127.0.0.1:{port}",
                serverSelectionTimeoutMS=200,
                connectTimeoutMS=100,
            )

            class DisconnectedResultStore:
                def __getitem__(self, key):
                    return real_db[key]

                @property
                def archive_result_parts(self):
                    return failing_client[platform.settings.mongodb_database].archive_result_parts

                def __getattr__(self, name):
                    return getattr(real_db, name)

            platform.db = DisconnectedResultStore()
            try:
                await control(owner, base, "resume", paused["stateVersion"])
                await platform.drain()
            finally:
                await failing_client.close()
                platform.db = real_db
        pending = (await owner.get(f"{base}/state")).json()
        assert pending["status"] == "ARCHIVE_PENDING", pending
        assert (await owner.get(f"{base}/results")).status_code == 409
        assert await platform.db.debate_events.count_documents({"session_id": sid}) > 0
        assert (await owner.get(f"{base}/events")).json()["items"][-1]["event"][
            "type"
        ] != "debate.completed"
        terminal = platform.store.terminal

        async def fail_terminal(*args):
            raise RedisConnectionError("Injected disconnect after the Mongo commit.")

        monkeypatch.setattr(platform.store, "terminal", fail_terminal)
        await platform.drain(repair=True)
        assert (await owner.get(f"{base}/results")).status_code == 200
        assert not any(
            item["event"]["type"] == "debate.completed"
            for item in (await owner.get(f"{base}/events?limit=100")).json()["items"]
        )
        monkeypatch.setattr(platform.store, "terminal", terminal)
        await platform.drain(repair=True)
        assert (await read_sse(owner, base))[-1]["type"] == "debate.completed"
        result = (await owner.get(f"{base}/results")).json()
        assert result["status"] == "COMPLETED", result
        assert result["result"]["rebuttalSatisfied"], result
        assert platform.engine.entries == 2
        assert await platform.store.redis.ttl(platform.store.key("debate", sid, "checkpoints")) > 0


@pytest.mark.asyncio
async def test_cancel_revocation_provider_failure_and_stale_fence(platform):
    async with httpx.AsyncClient(
        base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15
    ) as owner:
        await register(owner, "cancel")
        base = await create(owner, platform.engine, key="cancel-before-claim")
        await control(owner, base, "start", 1)
        await control(owner, base, "cancel", 2)
        await platform.drain()
        result = (await owner.get(f"{base}/results")).json()
        assert result["status"] == "CANCELLED", result
        assert platform.engine.entries == 0
        created = await create(owner, platform.engine, key="revocation")
        snapshot = (await owner.get(f"{created}/state")).json()
        ready = asyncio.Event()
        stream = asyncio.create_task(
            read_sse(owner, created, position=snapshot["cursor"], ready=ready)
        )
        await asyncio.wait_for(ready.wait(), 5)
        logout = await owner.post(f"{PREFIX}/auth/logout-all")
        assert logout.status_code == 204
        assert await asyncio.wait_for(stream, 5) == []
        assert (await owner.get(f"{created}/state")).status_code == 401
        login = await owner.post(
            f"{PREFIX}/auth/login", json={"email": "cancel@example.com", "password": PASSWORD}
        )
        assert login.status_code == 200
        owner.headers["X-CSRF-Token"] = login.json()["csrfToken"]

        platform.engine.fixture_enabled = False
        unavailable = await create(owner, platform.engine, key="provider")
        await control(owner, unavailable, "start", 1)
        await platform.drain()
        failure = (await owner.get(f"{unavailable}/results")).json()
        assert failure["status"] == "FAILED" and failure["errorCode"] == "PROVIDER_NOT_CONFIGURED"

        fenced = await create(owner, platform.engine, key="fencing")
        sid = fenced.rsplit("/", 1)[-1]
        start = await control(owner, fenced, "start", 1)
        fence, _, _ = await platform.store.claim("debate", sid, start["jobId"])
        event = DebateEvent(
            event_id="fixture",
            session_id=sid,
            attempt=1,
            environment_revision=1,
            type="agent.started",
        )
        cursor = await platform.store.publish("debate", sid, fence, event)
        assert await platform.store.publish("debate", sid, fence, event) == cursor
        with pytest.raises(IntegrityError):
            await platform.store.publish(
                "debate",
                sid,
                fence,
                event.model_copy(
                    update={"payload": {"different": True}},
                ),
            )
        await platform.store.redis.delete(platform.store.key("debate", sid, "lease"))
        with pytest.raises(FenceLost):
            await platform.store.publish("debate", sid, fence, event)
        await platform.drain(repair=True)
        crash = (await owner.get(f"{fenced}/results")).json()
        assert crash["errorCode"] == "EXECUTION_INTERRUPTED_OUTCOME_UNKNOWN"
        assert not crash["traceComplete"]
        assert platform.engine.entries == 1


@pytest.mark.asyncio
async def test_inflight_controls_and_navigation_failures(platform):
    platform.engine.hold = True
    async with httpx.AsyncClient(
        base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15
    ) as owner:
        await register(owner, "inflight")
        base = await create(owner, platform.engine, key="cancel-inflight")
        await control(owner, base, "start", 1)
        worker = asyncio.create_task(platform.drain())
        try:
            await asyncio.wait_for(platform.engine.at_proposal.wait(), 10)
            snapshot = (await owner.get(f"{base}/state")).json()
            challenge = await owner.post(
                f"{base}/challenge",
                json={
                    "expectedVersion": snapshot["stateVersion"],
                    "reason": "Assess clearance.",
                    "targetAgentId": platform.engine.agents[0].agent_id,
                },
                headers={"Idempotency-Key": "human-challenge"},
            )
            assert challenge.status_code == 202, challenge.text
            await control(owner, base, "cancel", challenge.json()["stateVersion"])
        finally:
            platform.engine.release.set()
            await worker
        result = (await owner.get(f"{base}/results")).json()
        assert result["status"] == "CANCELLED" and result["result"]["initialProposals"], result
        assert any(
            frame["type"] == "execution.cancellation_detected"
            for frame in await read_sse(owner, base)
        )

        platform.engine.hold = False
        blocked = await owner.get(f"{PREFIX}/scenarios/blocked")
        environment = blocked.json()["environment"]
        replan = await owner.post(
            f"{base}/replan",
            json={
                "environment": {
                    "grid": environment["grid"],
                    "mission": mission(revision=2),
                },
            },
            headers={"Idempotency-Key": "linked-replan"},
        )
        assert replan.status_code == 201, replan.text
        revised = f"{PREFIX}/debates/{replan.json()['sessionId']}"
        detail = (await owner.get(revised)).json()
        assert detail["summary"]["parentSessionId"] == base.rsplit("/", 1)[-1]
        assert detail["config"]["environmentSummary"]["environmentRevision"] == 2
        preview = await owner.post(
            f"{PREFIX}/navigation/preview", json={"environment": environment}
        )
        assert preview.status_code == 200 and not preview.json()["verification"]["valid"]
        await control(owner, revised, "start", 1)
        await platform.drain()
        result = (await owner.get(f"{revised}/results")).json()
        assert result["result"]["selectedCandidateId"] is None, result
        assert not result["result"]["rebuttalSatisfied"]


@pytest.mark.asyncio
async def test_password_rotation_profile_and_quota_race(platform):
    async with (
        httpx.AsyncClient(base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15) as owner,
        httpx.AsyncClient(base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15) as old,
    ):
        await register(owner, "rotation")
        logged_in = await old.post(
            f"{PREFIX}/auth/login",
            json={
                "email": "rotation@example.com",
                "password": PASSWORD,
            },
        )
        assert logged_in.status_code == 200
        old.headers["X-CSRF-Token"] = logged_in.json()["csrfToken"]
        assert len((await owner.get(f"{PREFIX}/auth/sessions")).json()) == 2
        rejected = await owner.patch(
            f"{PREFIX}/users/me", json={"displayName": "Updated"}, headers={"X-CSRF-Token": "bad"}
        )
        assert rejected.status_code == 403
        changed = await owner.patch(f"{PREFIX}/users/me", json={"displayName": "Updated"})
        assert changed.json()["displayName"] == "Updated"
        new_password = "A separate platform password"
        rotated = await owner.post(
            f"{PREFIX}/users/me/password",
            json={
                "currentPassword": PASSWORD,
                "newPassword": new_password,
            },
        )
        assert rotated.status_code == 200, rotated.text
        owner.headers["X-CSRF-Token"] = rotated.json()["csrfToken"]
        assert (await old.get(f"{PREFIX}/auth/me")).status_code == 401

        bases = [await create(owner, platform.engine, key=f"quota-{i}") for i in range(3)]
        starts = await asyncio.gather(
            *[
                owner.post(
                    f"{base}/start",
                    json={"expectedVersion": 1},
                    headers={"Idempotency-Key": "start"},
                )
                for base in bases
            ]
        )
        assert sorted(response.status_code for response in starts) == [202, 202, 429]
        usage = (await owner.get(f"{PREFIX}/users/me/usage")).json()
        assert usage["activeDebates"] == 2
        await platform.drain()
        usage = (await owner.get(f"{PREFIX}/users/me/usage")).json()
        assert usage["activeDebates"] == 0 and usage["archivedDebatesLast30Days"] == 2


@pytest.mark.asyncio
async def test_real_provider_http_end_to_end(platform):
    """Opt-in: exercise the actual provider through HTTP and ARQ with no model fixture."""
    if os.getenv("ROBODEBATE_RUN_REAL_LLM_TESTS") != "1":
        pytest.skip("Real model calls need explicit opt-in.")
    config = Settings()
    if not config.has_groq_credentials and not config.has_gemini_credentials:
        pytest.skip("No Groq or Gemini credentials are configured.")
    provider = config.llm_primary_provider
    if not (
        (provider == "groq" and config.has_groq_credentials)
        or (provider == "gemini" and config.has_gemini_credentials)
    ):
        pytest.skip("The configured primary provider has no credentials.")
    execution_settings = platform.settings.model_copy(
        update={
            "groq_api_key": config.groq_api_key,
            "gemini_api_key": config.gemini_api_key,
        }
    )
    if (
        config.llm_primary_provider != "groq"
        or config.llm_primary_model_id != "openai/gpt-oss-120b"
    ):
        pytest.skip("This smoke test currently targets the standard Groq deployment profile.")
    model_configs = platform.engine
    platform.engine = ProductionEngine(execution_settings)
    async with httpx.AsyncClient(
        base_url=platform.url, headers={"Origin": ORIGIN}, timeout=135
    ) as owner:
        await register(owner, "real-provider")
        body = debate_payload(model_configs)
        body["budgets"] = {"maxRounds": 1, "maxDurationS": 180, "perCallTimeoutS": 30}
        response = await owner.post(
            f"{PREFIX}/debates", json=body, headers={"Idempotency-Key": "real-provider"}
        )
        assert response.status_code == 201, response.text
        base = f"{PREFIX}/debates/{response.json()['sessionId']}"
        await control(owner, base, "start", 1)
        await platform.drain()
        result = (await owner.get(f"{base}/results")).json()
        debate = result.get("result") or {}
        diagnostic = {
            "status": result["status"],
            "errorCode": result.get("errorCode"),
            "stopReason": debate.get("stopReason"),
            "initialProposals": len(debate.get("initialProposals", {})),
            "failures": [(f["phase"], f["code"]) for f in debate.get("failures", [])],
        }
        assert result["status"] == "COMPLETED" and result["traceComplete"], diagnostic
        assert debate["rebuttalSatisfied"], diagnostic
        assert len(result["result"]["initialProposals"]) >= 2
        verdict = debate["verdict"]
        assert not verdict["fallbackUsed"], verdict.get("fallbackReason")
        assert result["result"]["selectedCandidateId"]


@pytest.mark.asyncio
async def test_missing_live_state_recovered_from_durable_queue_milestone(platform):
    async with httpx.AsyncClient(
        base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15
    ) as owner:
        await register(owner, "redis-loss")
        base = await create(owner, platform.engine)
        await control(owner, base, "start", 1)
        sid = base.rsplit("/", 1)[-1]
        state = platform.store.key("debate", sid, "state")
        events = platform.store.key("debate", sid, "events")
        await platform.store.redis.delete(state, events)
        assert (await owner.get(f"{base}/state")).status_code == 503
        await platform.drain(repair=True)
        archived = (await owner.get(f"{base}/results")).json()
        assert archived["errorCode"] == "LIVE_STATE_LOST", archived
        assert not archived["traceComplete"]
        assert platform.engine.entries == 0
        usage = (await owner.get(f"{PREFIX}/users/me/usage")).json()
        assert usage["activeDebates"] == 0


@pytest.mark.asyncio
async def test_independent_production_worker_archives_missing_provider(platform):
    env = {
        **os.environ,
        "MONGODB_URI": platform.settings.mongodb_uri.get_secret_value(),
        "MONGODB_DATABASE": platform.settings.mongodb_database,
        "REDIS_URL": platform.settings.redis_url.get_secret_value(),
        "PLATFORM_NAMESPACE": platform.settings.platform_namespace,
        "GROQ_API_KEY": "",
        "GEMINI_API_KEY": "",
        "LOG_LEVEL": "WARNING",
    }
    worker = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "arq",
        "app.workers.settings.WorkerSettings",
        env=env,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(10):
            while not await platform.store.redis.exists(platform.store.health("debate")):
                assert worker.returncode is None
                await asyncio.sleep(0.05)
        async with httpx.AsyncClient(
            base_url=platform.url, headers={"Origin": ORIGIN}, timeout=15
        ) as owner:
            await register(owner, "separate-process")
            base = await create(owner, platform.engine)
            await control(owner, base, "start", 1)
            frames = await read_sse(owner, base)
            assert frames[-1]["type"] == "debate.failed"
            result = (await owner.get(f"{base}/results")).json()
            assert result["status"] == "FAILED"
            assert result["errorCode"] == "PROVIDER_NOT_CONFIGURED"
            assert platform.engine.entries == 0
    finally:
        if worker.returncode is None:
            worker.terminate()
        await asyncio.wait_for(worker.wait(), 10)
