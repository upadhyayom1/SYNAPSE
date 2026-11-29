# RoboDebate backend implementation

The initial checkout exposed infrastructure health routes. It already contained
the agent runtime, LangGraph orchestration, judge, benchmark runner and
deterministic grid planners. The integration briefs are under ignored
`personal/`. Member 2's removed implementation guide was reviewed from Git revision
`a10a5b7`. No separate Member 1 or 3 implementation notes were found.

| Owner | Actual integration boundary |
|---|---|
| Agent runtime | `BoundedAgentRuntime(navigation=..., settings=..., provider_factory=...)`, async `execute(AgentPhaseRequest) -> AgentPhaseResult` |
| Navigation | `GridNavigationPortAdapter(GridEnvironment, environment_id=..., cell_size_m=..., constraints=...)`, async `generate(GeneratePathRequest)` and `evaluate(EvaluatePathRequest)` |
| Orchestration | Async `run_debate(config, runtime, event_sink, control, *, judge_model, checkpointer, thread_id, navigation_port)`; keyword-only `resume_debate` with the same frozen config and thread |
| Judge | `LangChainJudgeModel(chat_model)`, async `evaluate(*, system_prompt, user_prompt, model_profile, timeout_s)` |
| Transport | Async `EventSink.publish(DebateEvent)`; `ControlPort` exposes cancellation, pause, wait and intervention polling |
| Benchmark | Async `run_benchmark(config, runtime, *, judge_model, event_sink, control, navigation_port)` |

ARQ 0.28 requires redis-py below 6. The lockfile uses redis-py 5.3 and
retains the Redis 7.4 server. The official LangGraph Redis saver requires
Redis JSON and the query engine, which the existing server does not supply.

## Runtime and storage

FastAPI, the interactive worker and the benchmark worker use the same Python
image. The API validates and freezes requests. ARQ workers own execution using
independent Redis and MongoDB pools. `app/workers/engine.py` composes the real
runtime and provider factory with the graph, judge and grid adapter. The
adapter translates the saved map revision into the grid's internal revision
and moves synchronous search and verification to bounded worker threads.
The tool adapter publishes actual calls from the runtime's server-bound
context. Graph projections and results retain the engine's metrics, evidence,
ranking, fallback and verdict.

The React app in this checkout is Vite-based and uses local engine or mock data
in existing code paths. The backend introduces a browser API and generated
contracts for that app. See the [route inventory and frontend integration
guide](./FRONTEND_API_INTEGRATION.md) for the full endpoint inventory.

### Redis

| Key below the configured namespace | Use |
|---|---|
| `{kind}:{sid}:state` | Owner, lifecycle version, dispatch generation, fence counter, small projection and last Redis Stream ID |
| `{kind}:{sid}:events` and `:dedup` | Ordered XADD/XREAD trace and logical ID fingerprints |
| `:candidates` and `:evidence` | Live public engine records |
| `:commands` and `:interventions` | Idempotent receipts, validated requests and worker delivery |
| `:lease` | Fenced, 30-second default lease with heartbeat every third of the lease lifetime |
| `:checkpoints` | LangGraph checkpoint bytes, parent links and pending writes in a Redis hash |
| `:frozen` | Immutable final result, archive identity and frozen event boundary |
| `active`, `quota:{kind}:{owner}` | Recovery index and admission sets reserved until terminal commit |
| `queue:{kind}`, `worker:{kind}` | ARQ queue and heartbeat per worker type |
| `rate:…` | Expiring rate-limit counters |

The run ID is enclosed in a Redis hash tag in the actual keys. The deployment
uses standalone Redis. WATCH/MULTI protects command and lifecycle transitions.
The stream append and state cursor update run together as a Lua operation.
A logical event retry must have the same content. Engine events regenerated
with a new timestamp retain the first accepted timestamp.

A start reserves a quota slot and creates one recoverable dispatch intent.
Retry with the same key returns the original receipt. Keys for live commands
remain available through the hot-state retention window. A pause is
acknowledged after the graph saves its interrupt, then releases the lease.
Resume queues the same attempt with a fresh dispatch generation. The engine's
original deadline continues during a pause. A cancellation request stops at a
cooperative boundary, and an in-flight provider request can still finish or
be billed. If an execution lease is lost, recovery archives the trustworthy
partial checkpoint and marks uncertain execution as incomplete. Recovery
avoids automatic model replay after an unknown external call outcome.
A known checkpointed pause can be acknowledged and resumed.

The reconciler repairs missing dispatches, expired leases, lost live state
with an acknowledged MongoDB milestone, pending archives, and committed
archives missing terminal notification. Archive retry uses the frozen result.
Hot-state expiry applies after commit and terminal publication. The default
grace interval is 24 hours. Redis has AOF and `noeviction`; Redis and MongoDB
retain the existing volumes. AOF can lose recent writes after abrupt host
failure. Results after total unarchived live-state loss contain an incomplete
trace rather than fabricated events.

The custom async checkpointer implements LangGraph's saver protocol on core
Redis commands. It stores typed LangGraph serialization in an execution-scoped
hash and fences writes. Plain Redis 7.4 can run this adapter. The standard
LangGraph Redis integration needs Redis JSON and the query engine.
[Redis LangGraph requirements](https://redis.io/docs/latest/integrate/langgraph/)
[LangGraph saver interface](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/checkpoint/base/__init__.py)
[ARQ worker and queue documentation](https://arq-docs.helpmanual.io/)

### MongoDB

| Collection | Storage and indexed access |
|---|---|
| `users` | Unique normalized email, Argon2id hash, preferences and security version |
| `auth_sessions` | Token digest as primary key, public session ID, owner/creation index, TTL on absolute expiry |
| `maps`, `map_revisions`, `agent_presets` | Owner/time listings, CAS revision updates and unique immutable map revision records |
| `debate_sessions`, `benchmark_runs` | Owner/time listings, status/time recovery index, frozen inputs, creation receipt and commit manifest |
| `debate_events` | Scoped archive sequence, logical event ID and Redis cursor indexes |
| `candidate_evidence`, `benchmark_trials` | Scoped archive sequence and owned candidate/evidence lookup |
| `archive_result_parts` | Bounded chunks for large canonical results and checksum-verified reconstruction |

The worker stages idempotent immutable rows, verifies digests and counts,
then conditionally commits one manifest on the run record. MongoDB
transactions and a replica set are unnecessary for this procedure. Partial
archive rows are inaccessible through results and exports. The last frozen
cursor defines the durable engine replay range. Live archive progress and
terminal events follow the frozen range. An identical retry uses the same
archive identity. Supported history deletion is soft deletion of committed
debates. Map deletion preserves previous debate snapshots.

### Security and limits

Account tokens are random 256-bit HttpOnly cookies. MongoDB stores only
digests. MongoDB checks expiry and revocation on each authenticated request,
and live SSE repeats this check at the configured interval. Authentication
mutations use trusted origins and a session-bound CSRF header. Password
change or logout-all invalidates older security versions. Production
environments use Secure cookies. Explicit credentialed CORS and a separate
Redis pool bound live HTTP readers. The application omits credentials from
JSON and event payloads and keeps raw provider prompts out of its logs.

Default platform limits include a 1 MiB request body, 60-by-60 grid,
two active debates and one active benchmark per owner, two interactive
worker slots and one dedicated benchmark worker slot, eight SSE streams per
API process with three per owner, and a ceiling of 5,000 engine events per
run. Event envelopes are bounded at 512 KiB. Benchmark admission checks
the sum of scheduled arm deadlines. The API reports per-request
`Server-Timing`. Claim events include observed queue wait where available.

The current navigation adapter verifies point-robot routes and returns modeled
distance, time, clearance, turn, energy and planner metrics. Finite-footprint
collision, ordered checkpoint missions and mid-run map mutation need engine
support. The platform rejects unsupported finite footprints and custom expansion limits. Linked replanning
reuses the real planner on a new frozen revision. Simulation exposes the real
verifier's output on a route; the interface has no separate physics timeline.
Email delivery, password reset, PDF and destructive account deletion are outside
this implementation.

## Requirements and acceptance

| Requirement | Backend path | Evidence |
|---|---|---|
| C01–C03, C05, B01–B03, F02–F04, F08 | `workers/engine.py`, `orchestration`, judge and worker tool adapter | Existing orchestration tests and actual worker graph with injected models. Live provider verification requires credentials. |
| C04, B04, F01, F03, F05 | Saved resources, scenarios, navigation endpoints and existing grid adapter | Existing planner tests and HTTP map revision, preview, verification and blocked-route checks. Point-robot limitations apply. |
| C06, F04, F06 | `persistence/live.py`, `persistence/checkpoints.py`, `persistence/archive.py`, `streaming/sse.py` | Real Redis, MongoDB, ARQ and HTTP clients. Reconnect, independent readers, revocation, archive retry, checkpoint resume and hot-state removal. |
| C07, F07 | Benchmark routes, isolated worker, existing A/B/C runner | Actual queue and result storage across three successful arms with injected model responses. |
| F09–F11 | Intervention controls, linked replan and audited choice, replay and exports | Live challenge receipt, in-flight cancellation, invalid/valid choice, linked replan, durable event paging and export checks. |
| Platform authentication | `auth/accounts.py`, `api/routes/accounts.py` | Two account isolation, CSRF, password rotation, login revocation and atomic quota race. |
| Release and contracts | Compose, `scripts/export_contracts.py`, `contracts/` | Independent worker process, live-readiness checks and deterministic schema regeneration. |

## Start and verify

From the repository root, with the existing `.env` and database volumes:

```bash
docker compose up -d --build backend worker benchmark-worker
docker compose ps
docker compose logs --tail 30 backend worker benchmark-worker

docker compose exec -T -e ROBODEBATE_RUN_PLATFORM_TESTS=1 backend \
  uv run --no-sync pytest -q
```

Add `-e ROBODEBATE_RUN_REAL_LLM_TESTS=1 -e RUN_REAL_LLM_SMOKE=1` to opt in
to provider calls with configured credentials. The integration suite uses an isolated MongoDB database and Redis
key namespace per test. The live-model test targets the standard configured
Groq profile. Workers require a restart after a source change. API development
reload remains enabled.

```bash
cd backend
uv lock --check
uv run --locked python scripts/export_contracts.py --check
uv run --locked ruff check .
```

Only regenerate contracts when changing API or event schemas. Run
`uv run --locked python scripts/export_contracts.py` from `backend`.

## Verification results

| Check | Observed result |
|---|---|
| Compose readiness | FastAPI, interactive worker, benchmark worker, MongoDB and Redis healthy. The API and both workers ran the same image. API and worker UID was 10001. |
| Full pytest in Compose | 112 passed, 3 skipped in 18.56 seconds. All three skips were credential-dependent provider tests. ARQ emitted 13 dependency deprecation warnings for its redis-py close call. |
| Live-store failure checks | Actual MongoDB staging followed by a PyMongo connection failure to an isolated unreachable endpoint. Recovery reused the archive after connectivity returned. An injected Redis notification failure after commit also recovered without re-entering the engine. |
| Independent production worker | The actual ARQ CLI worker archived and streamed `PROVIDER_NOT_CONFIGURED` with the provider keys absent. |
| Changed Python code | Targeted Ruff lint passed. Full backend Ruff found 283 issues in existing code, compared with 284 in the original checkout. |
| Lock and contracts | `uv lock --check`, contract regeneration check, Compose validation, and `git diff --check` passed. |

The local fixture run used actual stores, queue, HTTP streaming, planning and
verification with deterministic model responses. One measured claim event
arrived over SSE 1.16 ms after its recorded timestamp. Twenty sequential
authenticated state requests had a 48.35 ms client-observed p95. The fixture
workflow took 1.218 s through registration, debate and result checks, before
the state timing sample and benchmark. These measurements are from one
local run. Provider quality, latency and billing remain unmeasured.

```bash
docker compose exec -T \
  -e ROBODEBATE_RUN_PLATFORM_TESTS=1 \
  -e ROBODEBATE_RUN_REAL_LLM_TESTS=1 \
  -e RUN_REAL_LLM_SMOKE=1 \
  backend uv run --no-sync pytest -q -rs
```
