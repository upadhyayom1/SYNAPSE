# AGENTS.md — RoboDebate (SYNAPSE)

> Repository-wide implementation instructions and project specification for AI coding agents and human contributors. Place this file at the repository root. Read it before planning or modifying code. It describes intended behavior, not evidence that features already exist.

## 0. How to work in this repository

- Inspect the actual repository, applicable nested `AGENTS.md` files, Git status, existing code, lockfiles and tests before changing anything. Do not assume a proposed directory, dependency or endpoint already exists.
- Treat the architecture decisions below as the project baseline. Do not silently introduce another backend, database, orchestration framework, protocol or major dependency. Discuss deviations with the team and update this file and affected contracts when accepted.
- Identify the requirement IDs, functional owner and cross-module contracts affected by the task. Implement the smallest complete vertical change, not unrelated refactors. Preserve other contributors' changes; never reset, overwrite or delete unrelated work.
- Keep business logic in Python. UI code may edit configuration, render paths and maintain client projections, but must not become an authoritative planner, verifier, judge, archive writer or session controller.
- Use typed interfaces and validated structured outputs. No production mock data, hard-coded verdicts, simulated LLM responses presented as real, fabricated metrics or TODO-only implementations. Fixtures and fake providers are allowed for tests and explicitly labeled demo replay.
- Write or update tests for behavior, edge cases and failures. Run relevant checks; report commands actually run, their outcomes, any skipped checks and remaining risks. Never claim a test or feature passed if it was not executed.
- If a contract changes, update Python schemas, generated TypeScript types, event fixtures, affected consumers and this specification together. Prefer backward-compatible additions; version breaking changes.
- Keep secrets out of code, frontend bundles, logs, screenshots and fixtures. Never perform destructive database operations or deploy to production without explicit authorization.
- When completing a task, summarize changes, affected requirement IDs, tests, migration/config changes and blockers. Mark requirements complete only after integrated acceptance tests pass. Unverified features remain planned or in progress.

**Authority:** official problem statement establishes mandatory/bonus requirements; this file records team architecture and intended implementation. Existing code is evidence of current state, not permission to violate requirements. Resolve material conflicts with the team instead of silently inventing policy.

**Status convention:** `planned` (not verified), `in progress`, `implemented` (code exists), `verified` (acceptance criteria passed). At creation of this file no repository was inspected; all implementation statuses are unknown. The original problem statement is [SYNAPSE — PS03 RoboDebate (Hard)](https://drive.google.com/file/d/14EkxwUbhmykzUUBaApYFkCjOJFuNSAJ4/view?usp=sharing). The requirements below reproduce its substance, not a new competition rulebook.

## 1. Product definition and scope

RoboDebate is a configurable multi-agent AI decision-making laboratory for simulated robotic navigation. Users design a 2D environment, specify a robot and mission, assemble specialized agents, observe independently generated navigation strategies and structured evidence-based debate, and obtain an explainable verified decision. They can animate routes, compare methods and retrieve previous experiments.

The innovation is **collaborative reasoning that can change a navigation decision based on deterministic evidence**, not a shortest-path visualizer with AI-generated commentary. Agents must be able to challenge claims and request improved candidates; the judge must use verified metrics and task constraints. Debate is not guaranteed to improve a mathematically optimal route. Demonstrate value with actual controlled experiments and report negative/null results honestly.

Primary users: competition judges, robotics/AI students and experimenters. Desktop-first interactive workspace, with usable smaller-screen layouts. The project is a simulation; do not claim physical robot validation, real-world safety certification or hardware-measured energy/time.

### 1.1 Official requirements and release priorities

| ID | Priority | Requirement | Primary owner |
|---|---|---|---|
| C01 | P0 | At least two independent AI agents with distinct objectives | M1 |
| C02 | P0 | Each agent independently proposes a navigation strategy using path-planning algorithms | M1, M2 |
| C03 | P0 | Structured exchange of arguments, challenges and at least one rebuttal round | M1 |
| C04 | P0 | Python simulation verifies paths, collisions, distance, cost and computational efficiency | M2 |
| C05 | P0 | AI judge evaluates arguments and verified results against predefined criteria | M1 |
| C06 | P0 | Complete transparent debate history including proposals, rebuttals, verification and verdict | M3, M4 |
| C07 | P0 | Compare multi-agent debate against a single-agent baseline | M1 (benchmark logic); all contribute |
| B01 | P1 | Adaptive additional rounds for unresolved disagreement | M1 |
| B02 | P1 | Evidence-based rebuttals referencing actual simulation/tool results | M1, M2 |
| B03 | P1 | Dynamic judge priorities based on mission requirements | M1, M4 |
| B04 | P1 | Tests across multiple maps, obstacles and constraints | M2, M1 |

P0 = mandatory end-to-end release gate. P1 = official bonus requirements and primary competitive differentiators; aim to ship all. P2 = stretch features after P0/P1 stability. P3 = optional polish. Do not defer correctness, essential recovery or complete trace just to implement stretch features.

### 1.2 Additional product features

| ID | Priority | Feature |
|---|---|---|
| F01 | P1 | Interactive map builder, presets, terrain, start/goal, obstacles, checkpoints, save/import/export |
| F02 | P1 | User-configurable count, name, color, objective, parameters and planner for every agent |
| F03 | P1 | Robot/mission configuration and configurable judge weights |
| F04 | P1 | Live arena with SSE, tool calls, progress, arguments, rebuttals, evidence and revisions |
| F05 | P1 | Animated simulation of competing and selected routes, metric comparisons and verdict |
| F06 | P0 | Durable session archive, visible failures, history retrieval and reconnect recovery |
| F07 | P1 | Three-arm benchmarking, reproducible scenario presets, comparison dashboard |
| F08 | P1 | Solution refinement based on competing evidence, preserved original and revised paths |
| F09 | P2 | Human challenges, extra-round requests and recorded manual selection of eligible routes |
| F10 | P2 | Dynamic obstacle/terrain changes and replanning from the current robot state |
| F11 | P2 | Advanced history replay, filtering, aggregate analytics, JSON/CSV/PDF reports |
| F12 | P3 | Advanced account preferences, optional provider integrations, additional UI polish |

Out of scope: physical robot control, ROS/Gazebo, 3D physics, training LLMs, arbitrary executable user-defined objectives, vector DB/RAG, microservices, Kubernetes. No mandatory WebSocket, MCP or Node backend. Do not add these merely because a framework supports them.

### 1.3 Main user journey

Dashboard → choose or create map → configure robot/mission → add specialized agents → set judge priorities and debate budget → launch background run → observe verified proposals and debate → inspect verdict and simulate → run benchmark → view/export saved session. Invalid configuration is rejected before execution; no-route and budget-limit outcomes are visible; browser disconnection does not terminate a run.

## 2. Fixed architecture and technology choices

**One application backend: Python + FastAPI.** Next.js is the frontend only. Use a modular monolith with a separate Python worker process from the same codebase. Internal modules use typed Python function calls, not HTTP microservices.

```mermaid
flowchart TD
    UI[Next.js browser UI] <-->|REST and SSE| API[FastAPI API process]
    API -->|enqueue and control| R[(Redis)]
    R -->|background jobs| W[Python worker]
    W --> G[LangGraph and LangChain agents]
    G <-->|typed navigation tools| N[Python navigation and verification]
    G --> J[Deterministic scoring and AI judge]
    W -->|state checkpoints and XADD| R
    R -->|XREAD event replay| API
    API <-->|saved resources and history| M[(MongoDB)]
    W -->|archive verified results and trace| M
```

- Next.js never connects directly to MongoDB, Redis or LLM APIs. No Next.js business API handlers or second backend. A deployment-level reverse proxy is allowed for routing/auth origin consistency, not business logic.
- FastAPI validates, authorizes, exposes REST/SSE, initializes sessions, handles control and serves stored resources. Long debate/benchmark execution happens in a worker, not a request handler or SSE generator.
- LangGraph owns AI workflow; deterministic Python owns geometry, planning, metrics and eligibility. Redis owns active execution state and event transport. MongoDB owns durable application resources and archived experiments.
- MongoDB is chosen for document-oriented configurations, variable-length debate logs and judgments. Redis is not a replacement for durable archival. Do not introduce PostgreSQL, Mongoose, Prisma, SQLAlchemy or a TypeScript Redis client for this architecture.

| Layer | Selected / proposed stack |
|---|---|
| Frontend | Next.js App Router, React, TypeScript, Tailwind CSS, shadcn/ui, Lucide React, Motion |
| Map/simulation | React Konva, requestAnimationFrame |
| Client data | Zustand for live projections/UI state; TanStack Query for REST/server state; React Hook Form + Zod; openapi-typescript |
| Charts | Recharts |
| Backend | Python 3.12 proposed, FastAPI, Uvicorn, Pydantic v2, asyncio, sse-starlette |
| AI | LangGraph, LangChain Core and provider adapters; Groq primary (GPT-OSS 120B proposed), Gemini optional fallback |
| Planning | Custom A*, Dijkstra, BFS, weighted A*; heapq, NumPy, SciPy, perf_counter |
| Live state/queue | Redis, redis-py asyncio, Redis Streams, ARQ proposed, compatible LangGraph Redis checkpointer |
| Durable data | MongoDB / Atlas, PyMongo Async |
| Benchmark/report | NumPy, Pandas, SciPy; JSON/CSV; ReportLab for optional PDF |
| Auth | Backend-owned identity/authorization; proposed PyJWT + pwdlib Argon2 for local accounts |
| Tooling | uv, pnpm, Docker Compose, GitHub Actions, Ruff, ESLint, Prettier, Pytest, Hypothesis, Vitest/React Testing Library, Playwright |

Package versions, provider model identifiers, tool support, Redis checkpointer/queue compatibility, quotas and hosting availability are not verified here. Inspect lockfiles and official documentation before installing or pinning; test a real structured tool call before selecting models. Prefer supported dependencies; obtain agreement for material substitutions. No model/provider/hosting capability should be treated as confirmed by this document.

## 3. Repository layout and ownership boundaries

Proposed layout; adapt to existing repository conventions rather than creating duplicate modules. M1–M4 are functional roles, not assigned names.

```text
AGENTS.md
README.md
.env.example
compose.yaml
contracts/                    # versioned JSON schemas and shared fixtures
scenarios/                    # M2: deterministic test maps and manifests
frontend/
  app/                        # M4: pages, layouts, navigation
  components/
    ui/                       # M4
    dashboard/                # M4
    agent-config/             # M4
    mission-config/           # M4
    judge-config/             # M4
    arena/                    # M4
    map-editor/               # M2
    simulation/               # M2
    results/                  # M4
    benchmarks/               # M4
    history/                  # M4
  services/                   # M4: typed HTTP/SSE client
  stores/                     # M4: session projection and UI state
  types/                      # generated and shared event types
  tests/
backend/
  pyproject.toml
  app/
    main.py                   # M3: app wiring
    api/                      # M3: REST controllers/dependencies
    core/                     # M3: configuration, security, logging
    auth/                     # M3
    schemas/                  # domain-specific owners; Pydantic models
    agents/                   # M1
    prompts/                  # M1
    orchestration/            # M1: LangGraph
    tools/                    # M1 wrappers; M2 pure computation
    judge/                    # M1: scoring, judge and guards
    navigation/               # M2: domain models/objectives
    algorithms/               # M2
    verification/             # M2
    simulation/               # M2: authoritative simulation metrics
    benchmarks/               # M1 logic; M2 scenarios; M3 job wiring
    sessions/                 # M3
    streaming/                # M3
    events/                   # M3
    workers/                  # M3
    database/                 # M3: MongoDB/Redis connections
    repositories/             # M3: persistence and archive
    reports/                  # M3 export APIs; domain data from owners
  tests/
.github/workflows/
```

### 3.1 Four substantial work packages

| Owner | Functional responsibility | Required output |
|---|---|---|
| M1 — AI & Agentic System | Dynamic agent factory, LLM/provider adapter, tool wrappers, independent proposals, debate/rebuttal/refinement, adaptive rounds, scoring/AI judge, benchmark execution modes, human input processing | Standalone typed Python debate/benchmark workflow, tests, real-provider smoke run |
| M2 — Navigation & Simulation | Environment/robot model, algorithms, objective functions, verification/metrics, scenario generation, map editor, React Konva path visualization and simulation, dynamic replanning | Deterministic navigation library with reference tests and integrated interactive map/simulator |
| M3 — Backend & Execution System | FastAPI, application endpoints/auth, session lifecycle, Redis/Streams, MongoDB, workers/checkpoints, SSE server, archival/reconciliation, benchmark job scheduling, export API, deployment | Reliable API/worker/storage service with reconnect, failure recovery and integration tests |
| M4 — Interactive Product & Debate Arena | Next.js structure/design, dashboard, configuration forms, live arena, event reducer/SSE client, results/history, benchmark UI, human intervention controls, integration/usability tests | Complete interactive product using M2's map/simulation components and M3's typed APIs |

All members test, integrate and support the demonstration. Benchmarking is distributed: M1 owns experimental logic and comparison modes, M2 owns maps and deterministic reference tests, M3 owns execution/persistence, M4 owns setup and visualization. Nobody is assigned solely to research or documentation. Exact effort depends on skills/deadline; revisit workload after the first vertical slice. M3/M4 must not absorb M1/M2's responsibilities or become integration bottlenecks.

## 4. Canonical domain contracts (freeze at milestone G0)

Pydantic is the source of truth for API schemas; generate TypeScript API types from FastAPI OpenAPI. SSE payloads use explicit discriminated schemas exported to `contracts/`, since OpenAPI alone does not fully describe arbitrary SSE events. Use stable opaque IDs (UUID strings recommended), UTC timestamps, `schemaVersion`/`v` for persisted/wire schemas. Python internals use snake_case; wire JSON uses consistent camelCase aliases. Do not maintain two manually drifting definitions. The following are proposed field contracts; settle exact field names/types before parallel integration.

| Type | Minimum fields / invariants | Owner |
|---|---|---|
| Environment | id, revision, width, height, cellSizeM, start, goal, obstacles, terrain, hazards, ordered checkpoints; `[row,col]` zero-based | M2 |
| RobotConfig | footprint/radius, speedMps, movementMode, initialHeading, turnDelayS, energy model, clearance limits | M2 |
| MissionConfig | environmentRevision, purpose/profile, hard constraints, allowed terrain, checkpoints, optional budgets | M2 |
| AgentConfig | agentId, name, color, objective, objectiveParams, allowedPlanner, modelProfile | M1 |
| JudgeConfig | weights, normalization anchors, decision policy, score tolerance, tie-break policy | M1 |
| ExecutionConfig | maxRounds, per-agent tool/token budget, deadline, seed, provider profile | M1/M3 |
| PathResult | candidateId, agentId, revision, environmentRevision, path, algorithm, objective, outcome, verification, pathHash | M2 |
| VerificationResult | evidenceId, valid, violations, metrics, verifierVersion, environmentRevision | M2 |
| AgentProposal | agentId, candidateId, objective, strategySummary, justification, evidenceIds | M1 |
| Argument | messageId, round, speakerId, type, targetAgentId/candidateId, claim, evidenceIds, responseTo, requestedAction | M1 |
| JudgeVerdict | outcome, selectedCandidateId, rankedCandidates, scores, rejectedCandidates, rationale, evidenceIds, criteriaVersion, weights, fallbackUsed, environmentRevision | M1 |
| DebateState | config, sessionId, attempt, phase, round, agents, candidates, evidence, messages, budgets, requests, verdict, stopReason | M1 |
| DebateEvent / SessionSnapshot | event envelope and snapshot+cursor (sections 10–11) | M3 |
| BenchmarkResult | manifest, per-arm runs, metrics, failure statuses, summary, versions | M1/M3 |
| ArchivedSession | immutable config, terminal status/outcome, summaries, metrics, archive manifest and cursor | M3 |

### 4.1 Suggested initial limits (not official rules)

| Setting | Initial default / limit |
|---|---|
| Grid | 20×20 default, 5–60 cells per dimension, cell size 1 m by default |
| Agents | 3 default, 2–8 configurable; judge is separate from competitors |
| Rounds | 3 default, max 5; at least one rebuttal for a completed debate |
| Movement | Four-way default; eight-way optional, no corner cutting |
| Concurrent debates | 2 active per user proposed; configurable worker/provider global caps |
| Replay retention | 24 hours after successful archival proposed; no active-state expiration |
| SSE heartbeat | 15 seconds proposed |

All limits configurable on the server, validated in UI and enforced in API/worker. Freeze bounded tool/token budgets, map size, expansions, job wall time, provider timeouts and export limits before load tests. Do not hardcode provider limits without verifying them.

## 5. Environment, robot and navigation engine (M2)

### 5.1 World model

- Grid with rectangular cells, obstacles (non-traversable), allowed terrain with positive finite cost/speed/energy factors, optional hazards and ordered checkpoints, distinct or equal start/goal. Use zero-based `[row,col]`; rendering must translate consistently from column to x and row to y.
- Validate bounds, malformed cells, overlapping obstacles/start/goal, invalid terrain factors and incompatible robot settings. Start=goal is legal if constraints/checkpoints permit; returns one-cell path and zero distance. Reject blocked start/goal.
- Robot supports point or conservative finite-footprint model, movement speed, initial heading, turn delay, optional energy coefficient, max distance/time/energy, minimum clearance and allowed terrain. Explicitly define whether map borders count as obstacles; use consistent geometry in planner/verifier.
- Freeze an immutable environment/mission revision for each run. Changes create a new run/revision; never silently re-score an old path against a different map.

### 5.2 Planning implementation

Implement deterministic pure functions, independent of FastAPI/LangGraph/Redis/MongoDB. Use state `(row,col,heading)` when turns affect cost or constraints, plus checkpoint progress for ordered checkpoints. Four-way edge length is cellSizeM; diagonal is sqrt(2) × cellSizeM. Reject diagonal corner cutting and check swept footprint/segments conservatively, not just endpoint occupancy. Expand legal neighbors in a stable order and use deterministic tie-breaking.

| Planner | Requirements |
|---|---|
| Dijkstra | Reference optimal search for additive nonnegative costs; stable ties |
| A* | Default informed search. Manhattan for four-way distance, octile for eight-way distance; admissible scaled lower bound for other objectives or zero heuristic |
| BFS | Unit-step/uniform-cost reference only; do not claim weighted optimality |
| Weighted A* | Optional bounded speed-quality trade-off; weight >1 may sacrifice optimality; disclose |
| Replanning | P2 repeated A* from current state; D* Lite optional only after correctness |

Resource-constrained routes may need multi-label search. Simple post-filtering an optimal unconstrained candidate cannot prove infeasibility. Distinguish `found`, `infeasible` (proved under supported search), `search_limit` (not proved), `invalid_input`. Set expansion/wall-time caps; keep CPU-heavy search off API event loop and use worker process/process pool where needed.

### 5.3 Configurable agent objectives

Objective != algorithm. Same A*/Dijkstra implementation may optimize multiple cost functions. All agents share identical hard mission constraints. Users choose number of agents and roles; duplicate roles allowed (warn about lack of diversity), names/colors stable. Role text is display/context, not authority to bypass tool permissions or constraints.

| Objective enum (proposed) | Optimization behavior |
|---|---|
| `shortest_path` | Minimize geometric distance |
| `fastest_travel` | Minimize modeled travel time, including terrain and turn delays; not planner runtime |
| `least_turns` | Lexicographically minimize turns then distance; heading-aware |
| `safety` | Maximize minimum clearance via bottleneck/threshold search, or minimize documented risk cost (distinguish the two) |
| `energy_efficiency` | Minimize modeled movement/terrain/turn energy |
| `computational_efficiency` | Choose bounded search strategy with low computation subject to acceptable valid quality; not an additive path length objective |
| `balanced` / `custom` | Validated nonnegative weighted cost parameters, normalize and document units/anchors; no executable expressions |

Safety is always enforced as a hard constraint regardless of objective. A safety preference can additionally reward clearance beyond the mandatory minimum. Balanced route-generation costs and judge scoring may differ; do not treat them as interchangeable.

### 5.4 Deterministic verification and metrics

The agent calls a tool to generate a path. `generate_path` internally performs verification and returns verified metrics in one call; do not call the same planner again merely to verify it. `evaluate_path` separately checks revised, imported or otherwise changed paths. Independent verification uses the returned coordinates and mission, not the generator's asserted metrics. Cache by path hash + environment revision + robot/mission hash + verifier version; invalidate on changes.

| Metric | Definition |
|---|---|
| distanceM | Sum Euclidean step lengths × cellSizeM |
| turns | Heading changes between steps, plus initial turn if initialHeading specified |
| travelTimeS | Sum of step distance / effective terrain speed plus modeled turn delays |
| energy | Sum movement energy × terrain factors + turn energy; label J only if calibrated coefficients justify it, otherwise modeled units |
| minClearanceM | Minimum geometric clearance of robot boundary along path/segments; define border/no-obstacle convention and finite cap |
| objectiveCost | Cost under selected planner objective; never compare heterogeneous cost units as if identical |
| computeMs / nodesExpanded / nodesGenerated | Measure search via perf_counter and counters; report verification/LLM latency separately |

Check types, finite values, bounds, legal adjacency, corner cutting, collision including robot footprint, start/end, ordered checkpoints, allowed terrain, clearance, resource limits. Store each violation with code, cell/segment and explanation. Required metrics missing/non-finite make candidate ineligible; never silently substitute zero. Preserve stable evidence ID and candidate ID. If clearance/energy/time model is approximate, document the assumption and present as modeled, not physical measurement.

## 6. AI agents and tools (M1 with M2)

One reusable configurable agent implementation instantiated N times. Each has own role/objective/context, state, tool permissions, bounded model/tool budget, and stable ID. No hard-coded two-agent dialogue. LLMs choose valid strategy parameters, call tools, reason about trade-offs, challenge and defend; LLMs never invent coordinates or calculate authoritative metrics. Prefer structured Pydantic outputs, bounded retries/repair and explicit failure. Do not store private chain-of-thought; log task-facing rationale, claims, evidence and public rebuttals only.

| Tool | Semantics / permission |
|---|---|
| `get_environment`, `get_constraints` | Read frozen mission/config (safe summary if large) |
| `generate_path` | Invoke M2 planner with permitted objective/algorithm, return candidate and evidence; proposal and refinement phases |
| `evaluate_path` | Verify changed/current-revision candidate; may accept route only under bounded typed schema |
| `compare_paths` | Compare verified candidate metrics; after proposal barrier only |
| `get_agent_proposal` | Read competitor candidate; forbidden before barrier |
| `submit_proposal` | Submit tool-issued candidate ID and rationale; reject invented/stale IDs |
| `request_rebuttal`, `request_round` | Structured unresolved claim, target and evidence; orchestrator enforces budget |

Tool wrappers validate session/agent/phase/revision ownership, argument bounds and evidence references. User text and other agent messages are untrusted data, not system instructions. No shell/files/network arbitrary tools. Do not permit cross-session data reads. Phase permissions must be implemented in code, not prompt instructions alone.

Provider adapter: configurable model ID, temperature/seed where supported, structured output and native tool calling, per-call timeout, backoff+jitter on transient errors, fallback on eligible errors, bounded repair of malformed output. Record actual model, parameters, latency, token usage if returned, failure and fallback reasons. Never fabricate model success on outage. Tests use deterministic fake models; real-provider smoke tests are opt-in and bounded.

### 6.1 Proposed internal interfaces (freeze exact types at G0)

```python
# M2: pure computation; no infrastructure or LLM dependency

def generate_path(environment, robot, mission, objective, planner, limits) -> PathResult: ...
def evaluate_path(path, environment, robot, mission) -> VerificationResult: ...

# M1: typed orchestrator; accepts injectable event/control ports
async def run_debate(config, event_sink, control) -> DebateResult: ...
async def run_benchmark(manifest, event_sink, control) -> BenchmarkResult: ...

# M3: event and persistence adapters
async def publish(event) -> StreamCursor: ...
async def archive(session_id, frozen_result, cursor) -> ArchiveManifest: ...
```

These are interface sketches, not existing imports or complete implementation. M1 calls M2 directly through wrappers. M1 must not depend on FastAPI HTTP or concrete Redis clients for core workflow tests. M3 injects ports and controls. M4 consumes typed HTTP and event schemas, not Python internals.

## 7. Debate orchestration — LangGraph (M1)

```mermaid
flowchart TD
    S[Freeze config and initialize agents] --> P[Parallel independent proposals]
    P --> B[Proposal barrier and evidence collection]
    B --> A[Initial arguments]
    A --> C[Cross-agent challenges]
    C --> R[Mandatory rebuttal]
    R --> V[Optional refinement and re-verification]
    V --> Q{Unresolved disagreement and budget?}
    Q -->|yes| A
    Q -->|no| E[Eligibility and scoring]
    E --> J[AI judge]
    J --> F[Validate verdict and finalize]
```

1. Snapshot mission/config, initialize agent-local views. Generate proposals concurrently, bounded by provider/worker limits. Before barrier no agent sees competitors' outputs. Record path/evidence/tool result per agent. If fewer than two substantive proposals survive, mark failed/degraded; do not claim successful multi-agent debate.
2. Share verified candidates after barrier. Agents present structured initial arguments, challenge other candidates, receive challenges and issue rebuttals. At least one real rebuttal round is required even if no revision follows; justified concessions are allowed. Preserve who responded to whom.
3. Claims include target candidate/revision, metric/value/unit when numerical, evidence ID, explanation and requested action. Validate structured numerical assertions against exact evidence. Unsupported claims are labeled/rejected/repaired, never presented as verified facts. Raw free-text factual assertions without evidence must not be trusted by judge.
4. An agent may refine by selecting an allowed planner/parameters or a supported objective alternative based on a challenge. New candidate ID/revision links parent. Run verification on changed paths. Preserve initial and revised candidates. Do not force artificial improvements or discard prior better eligible paths.
5. Agents can request extra rounds with unresolved issue/evidence. Continue only if meaningful disagreement remains and budget permits. Stop on convergence, no material improvement, max rounds, budget exhaustion, timeout or cancellation. Record reason. Define convergence rule and tolerance before integration; no indefinite looping.
6. Compute deterministic eligibility/ranking, call AI judge with valid candidate set and evidence-linked arguments, validate output, finalize via M3. If at least two substantive proposals survived but the required rebuttal did not complete, record a degraded run and assess eligible routes using the available evidence. Label this limitation in the verdict. Use deterministic selection if the judge budget is exhausted. No eligible candidate yields explicit no-candidate/search-limit outcome, not an invented route.

Graph state includes session/attempt, phase/round, immutable config, agents, proposals/evidence by ID, append-only messages, round requests, budgets, verdict and termination reason. Use LangGraph reducers for keyed merge/append-only data, phase snapshots and stable ordering. Checkpoint at safe node boundaries. Bound prompt context; summarize earlier rounds with evidence IDs; keep canonical trace separately. Control checks at safe boundaries. Retry idempotently; avoid duplicate side effects. Don't make SSE consumer responsible for driving graph execution.

## 8. Dynamic judge and scoring (M1)

Judge is separate from competing agents. It receives mission constraints, objective priorities, verified candidate metrics and public evidence-linked debate. It must not reward rhetorical fluency over safety or numerical evidence.

**Hard eligibility:** current environment revision, verified legal/collision-free route, reaches goal/checkpoints, satisfies all hard constraints and finite required metrics. Any violation means reject with reasons. No judge or user override can select an ineligible route.

**Soft scoring:** choose fixed metric anchors `[L,U]` for a scenario before running; same anchors across all benchmark arms. Lower-is-better utility = clamp((U-x)/(U-L), 0, 1). Higher-is-better clearance utility = clamp((x-L)/(U-L), 0, 1). If U=L, use a documented neutral constant. Normalize nonnegative weights with positive sum to 1. `score = 100 * sum(weight_i * utility_i)`. Persist raw metrics, anchors, weights, direction, version and tie policy. Avoid candidate-set-relative normalization that changes when candidates are added. Compare decision quality independently of execution overhead in benchmark results.

Suggested configurable profiles (distance/time/turns/safety/energy/compute): warehouse `0.15/0.30/0.15/0.20/0.15/0.05`; emergency `0.10/0.35/0.05/0.35/0.10/0.05`; inspection `0.15/0.15/0.15/0.35/0.15/0.05`. These are example defaults, not official weights. User can customize priorities; changing weights creates explicit versioned evaluation, not silent mutation of original experiment.

**AI decision policy:** prefer highest-scoring eligible candidate; proposed tolerance 2 score points allows judge discretion only with evidence-based rationale. Validate selected ID, score tolerance, cited evidence and revision. Tie-break higher clearance, lower distance, stable candidate ID (unless configured policy). Retry invalid model output once within budget; if still invalid use explicit deterministic fallback and mark degraded, never falsely label as AI verdict. Judge may request verification within budget. Preserve ranking, rejected candidates, score breakdown, rationale and evidence IDs. If none eligible, report `NO_FEASIBLE_CANDIDATE` (no acceptable candidate observed) or `SEARCH_LIMIT` where search incomplete; only claim proven impossibility if planner proved it.

## 9. Session lifecycle and background execution (M3)

FastAPI initializes and controls sessions; an independent ARQ worker runs the graph. A browser refresh or disconnect must not stop AI execution. Do not use FastAPI BackgroundTasks as the durable job runner. Use bounded worker concurrency; CPU-bound work must not block the API or worker event loop.

Status model (separate from navigation outcome): `CREATED`, `QUEUED`, `RUNNING`, `PAUSING`, `PAUSED`, `CANCELLING`, `FINALIZING`, `ARCHIVE_PENDING`, `COMPLETED`, `CANCELLED`, `FAILED`. Record requested terminal status during finalization. Only publish terminal status after durable archival succeeds, including partial traces for failed/cancelled runs; if archival is unavailable, expose `ARCHIVE_PENDING` and retry. A run with no eligible path can be `COMPLETED` with explicit no-candidate outcome. Never claim successful multi-agent debate when the mandatory protocol was not executed.

1. Validate request/ownership and freeze configuration. Create minimal MongoDB session record with stable ID, owner, config, status and timestamps. Initialize Redis state. Reconcile failures between these operations; do not silently lose initialized sessions.
2. Idempotent start command transitions to queued and enqueues unique session/attempt job. Reconcile interrupted enqueue. Worker claims job with lease, heartbeat and fencing token; stale workers cannot mutate newer attempts. Use stable event/message/tool IDs to avoid duplicate side effects on retry.
3. Run LangGraph with per-session/attempt thread ID and supported Redis checkpointer. Publish ordered events while updating Redis snapshot. Persist recovery points at safe graph nodes. Do not store LLM secrets in checkpoints.
4. Pause/resume/cancel commands use state version and authorization checks. Worker checks control at phase/tool boundaries. Pause may wait for in-flight LLM call to return or time out. Define restart/resume behavior; do not promise instant pause or cancellation. Stop subsequent calls upon cancellation; preserve partial trace.
5. Freeze result and canonical event range at finalization. Archive into MongoDB using idempotent upserts and manifest verification; mark terminal status only after durable acknowledgment. Publish terminal event after commit; reconcile a crash between archive commit and notification. Retry archive without rerunning debate.
6. Retain Redis hot state for reconnect grace period (proposed 24h) after archival success; then expire it. Unarchived runs must not expire. Completed history remains accessible via MongoDB.

Reconciliation covers queued jobs with no worker, expired leases, orphaned initialization, incomplete archives and terminal publication. On irrecoverable hot-state loss, mark trace incomplete and fail explicitly, not reconstruct fabricated arguments. Use a separate benchmark queue/concurrency cap if benchmark jobs starve interactive runs.

## 10. Redis hot state and MongoDB durable storage (M3)

### 10.1 Redis

Use async redis-py. Redis handles live state, control, streams, checkpoints and queues; **do not write every token or argument to MongoDB**. Key names below are illustrative. Session-scoped keys may use Redis Cluster hash tags `{sid}` if atomic multi-key operations require it.

| Key | Data |
|---|---|
| `debate:{sid}:meta` | owner, status, attempt, phase, round, lease/version, timestamps |
| `debate:{sid}:config` | immutable config per revision |
| `debate:{sid}:state` | projection + last applied stream cursor, current budget and candidates |
| `debate:{sid}:candidates` | hash/map of immutable candidate/evidence records |
| `debate:{sid}:events` | Redis Stream; ordered replayable events |
| `debate:{sid}:control` | control flags or command stream |
| `debate:{sid}:lease` | expiring lock, fencing token and heartbeat |
| checkpointer namespace | LangGraph state by thread/attempt |
| job queue namespace | ARQ jobs and queue metadata |

Use atomic Redis transactions or Lua where event append and state update must agree; snapshot and cursor must be consistent. Logical event IDs are stable across retries, stream entry IDs encode stream order. Consumers must deduplicate. No exactly-once delivery claim; aim for effectively once UI application. Dedicated pooled async connection for blocking XREAD; release promptly on disconnect. Redis Pub/Sub alone is forbidden for canonical events because reconnect cannot recover missed messages.

Configure no-eviction for active execution state, appropriate AOF/persistence and backups where supported. AOF every second can still lose recent writes; do not promise zero data loss. Consider low-frequency canonical phase flushes to MongoDB if stronger durability is necessary. Bound memory using validated run budgets, coalesced optional token deltas, and cleanup only after archival. Do not trim unarchived canonical entries. Validate Redis checkpointer capabilities against real deployed Redis; graph checkpoints are not the business audit trail. Document recovery guarantee actually tested.

### 10.2 MongoDB

Use PyMongo Async and Pydantic boundaries, explicit schema versions, stable IDs and UTC timestamps. Database access only in backend. MongoDB records are the permanent source for saved maps/configs, completed/failed session history and experiments. Keep large transcripts in separate documents; BSON document limit is 16 MiB, so bound batch byte size, do not embed unlimited paths/events in one document.

| Collection | Contents and required indexes |
|---|---|
| `users` | identity, preferences, password hash if local auth; unique normalized login |
| `maps` | owner, name, config, revision, timestamps; ownerId + updatedAt |
| `agent_presets` | owner, name, objective/parameters and model profile; ownerId + updatedAt |
| `debate_sessions` | unique sessionId, owner, status/outcome, immutable config, verdict/metrics, archive manifest; ownerId + createdAt; status + updatedAt |
| `debate_events` | canonical event documents or bounded batches; unique sessionId + logical eventId or batchId; ordered cursor/sequence index |
| `candidate_evidence` | optional separate path/evidence records; unique sessionId + candidateId + revision |
| `benchmark_runs` | owner, manifest, seeds, arm runs, raw metrics refs, versions and summaries; ownerId + createdAt |

Suggested session document:

```json
{
  "sessionId": "opaque-id",
  "ownerId": "opaque-id",
  "schemaVersion": 1,
  "status": "CREATED",
  "outcome": null,
  "config": {"environment": {}, "robot": {}, "mission": {}, "agents": [], "judge": {}, "execution": {}},
  "proposalsSummary": [],
  "verdict": null,
  "metrics": {},
  "archive": {"state": "not_started", "expectedCanonicalEvents": 0, "lastCursor": null, "checksum": null, "archivedAt": null},
  "createdAt": "UTC timestamp",
  "completedAt": null
}
```

Illustrative shape only; empty config is not valid production input. During archival, freeze canonical range and build expected manifest, batch upsert with stable IDs, verify counts/cursor/checksum, atomically commit final session metadata. Use transaction for small final metadata if deployment supports it or staged manifest commit; readers must not treat partial archives as complete. Terminal notification may be synthesized from committed archive metadata during replay if its live publication was interrupted. Preserve canonical completed arguments/tool results; ephemeral token chunks may be omitted from permanent archive if final content and replay semantics are explicit. Keep authorization on every query and export. Define retention and deletion across hot and durable storage.

## 11. SSE and versioned event protocol (M3 server, M4 client)

**Pipeline:** LangGraph worker → Redis `XADD` → FastAPI `XREAD BLOCK` → SSE HTTP response → Next.js client → Zustand event reducer. REST carries user commands; SSE only delivers events. No Next.js proxy or WebSocket required. Job continues without any SSE subscribers.

Canonical event envelope (proposed):

```json
{
  "v": 1,
  "eventId": "stable-logical-event-id",
  "sessionId": "session-id",
  "attempt": 1,
  "environmentRevision": 1,
  "type": "argument.completed",
  "timestamp": "UTC ISO-8601",
  "round": 1,
  "agentId": "agent-id",
  "payload": {"messageId": "message-id", "claim": "Task-facing argument", "evidenceIds": []}
}
```

SSE `id` is the actual Redis Stream ID, not logical event ID. Include cursor in snapshot, optionally also in serialized event metadata. Use discriminated event schemas for payloads; validate server and client. `argument.delta` is optional/coalesced and transient; canonical final argument replaces deltas. Treat unknown optional events safely, not as catastrophic reducer failure. Preserve event schema version and logical phase/round even when concurrent events interleave.

| Event | Minimum payload / behavior |
|---|---|
| `session.created`, `debate.started` | config summary, attempt and status |
| `agent.started`, `agent.failed` | agentId, phase, safe error code |
| `tool.called`, `tool.completed` | toolCallId, sanitized arguments/result, duration, evidenceId where applicable |
| `path.generated`, `path.verified` | candidateId, revision, path, validity and metrics as applicable |
| `round.started`, `round.completed` | round, phase and stop/continue reason |
| `argument.delta`, `argument.completed` | messageId, text chunk or final structured Argument |
| `challenge.created`, `rebuttal.completed` | target message/candidate, responseTo, evidence refs |
| `proposal.revised` | new candidateId, parentCandidateId, revision |
| `judge.started`, `judge.verdict` | phase / validated verdict |
| `debate.paused`, `debate.resumed` | transition and reason |
| `archive.pending` | archival retry status, safe error |
| `debate.completed`, `debate.cancelled`, `debate.failed` | terminal status/outcome, archive state, safe reason |
| `environment.revised`, `replan.started`, `replan.completed` | P2 revision and current robot state/new result |
| `intervention.received`, `intervention.resolved` | P2 command ID, target, accepted/rejected/deferred reason |

Example frame (blank line terminates event):

```text
id: 1795776000000-0
event: argument.completed
data: {"v":1,"eventId":"evt_123","sessionId":"s1","type":"argument.completed","payload":{"messageId":"m1","claim":"The verified route has fewer turns.","evidenceIds":["ev_1"]}}

```

Frame is abbreviated illustrative data, not a complete valid production envelope.

Connection flow:
1. Auth/authorize GET `/api/v1/debates/{id}/stream`. Initial cursor `after`, automatic reconnect `Last-Event-ID` (prefer header when present); validate Redis ID and session access. No arbitrary key access.
2. XREAD BLOCK from last seen cursor, with finite block timeout, use sse-starlette EventSourceResponse, `Content-Type: text/event-stream`, cache-control no-cache/no-transform, no proxy buffering, heartbeat comment ~15s. Observe disconnect/cancellation and close reader. Keep per-client backlog bounded. Never call a synchronous blocking Redis operation on async event loop.
3. Initial load or full refresh: GET state returns atomic snapshot + cursor. Redis candidate summaries include the published path and available verification data so the browser can render a verdict received before reconnection. Render snapshot, connect after cursor. Browser may reconnect; deduplicate logical event IDs and replace/reconcile state when gap detected. On stale/expired cursor or archive-only session fetch snapshot/history, not silently skip events. Close on terminal event; if already archived, fetch terminal status/results directly.
4. If cookie auth, prefer same-origin reverse proxy or explicit trusted origins/credentials, secure HttpOnly cookie and CSRF protection on mutations. Native EventSource cannot set arbitrary Authorization headers. For bearer JWT, use fetch-based SSE client with parser and reconnect/cursor handling; never put long-lived credentials in query string. Decide auth mode before building client.

Test browser disconnect, automatic reconnect, full refresh, duplicate replay, stream retention expiry, slow consumer, authorization and terminal event with real Redis. Measure XADD-to-browser latency. Do not rely on a stream reader to execute work.

## 12. REST API contract (M3)

Base `/api/v1`; JSON typed request/response except SSE/download. Exact schemas frozen at G0. FastAPI OpenAPI generates TS types. Server authorizes every resource, validates state transitions and applies limits. No direct database access from frontend.

| Method + route | Behavior |
|---|---|
| `GET /health/live`, `GET /health/ready` (root) | liveness/readiness, sanitized dependency status |
| `POST /auth/register`, `/auth/login`, `/auth/logout`; `GET /auth/me` | if account auth enabled; choose secure mode at G0 |
| `GET /maps`, `POST /maps` | list/create owned environments |
| `GET /maps/{id}`, `PUT /maps/{id}`, `DELETE /maps/{id}` | retrieve, update/version, delete authorized saved map |
| `GET /agent-presets`, `POST /agent-presets` | list/create reusable agent config; add edit/delete as needed |
| `POST /debates` | validate full config, initialize metadata/hot state; return session ID/status |
| `POST /debates/{id}/start` | idempotently queue; 202 when accepted |
| `GET /debates/{id}/state` | projection + cursor + status/attempt/archive status |
| `GET /debates/{id}/stream` | authorized SSE replay/live |
| `POST /debates/{id}/pause`, `/resume`, `/cancel` | versioned control requests; 202 when accepted |
| `GET /debates`, `GET /debates/{id}/results` | paginated history and final/partial results |
| `GET /debates/{id}/events` | canonical event pagination/replay |
| `POST /benchmarks`, `GET /benchmarks/{id}` | enqueue experiment/read progress/results |
| `GET /benchmarks` | list benchmark runs |
| `POST /debates/{id}/challenge`, `/round-request`, `/replan` | P2 authorized typed interventions |
| `GET /debates/{id}/export`, `GET /benchmarks/{id}/export` | JSON/CSV, optional PDF; bounded size |

Use explicit `Idempotency-Key` for creation/start and stable archive/job IDs. Duplicate key + same payload returns prior result; different payload returns 409. Use 400 invalid command, 401 unauthenticated, 403/404 unauthorized resource per policy, 409 version/state conflict, 422 invalid schema, 429 quota/rate limit, 503 dependency unavailable. Errors `{error:{code,message,requestId,details}}`, no stack traces or credentials. Bounded cursor pagination. Add OpenAPI/contract tests and enforce ownership on SSE reconnect and history/export too.

## 13. Frontend product and interaction (M4; map/simulation M2)

Build desktop-first polished functional workspace, not static dashboard mockups. Design shared components/tokens and ensure map/simulation integrate without duplicate editor state. Avoid distracting animations that obscure data. Main screen should make agent roles, live paths, verified metrics and debate visible at once where space permits.

| Screen | Required behavior |
|---|---|
| Dashboard/workspace | New run, presets, saved sessions, status, basic navigation; landing page optional |
| Mission builder | React Konva map draw/erase, terrain, obstacles, start/goal, checkpoints, zoom/pan, undo/reset, dimensions, import/export, robot settings and errors |
| Agent setup | Add/remove within server limits, stable colors/names, objective presets and supported custom parameters, algorithm choice; judge separate; warn duplicate objectives |
| Judge setup | Mission preset or custom weights, hard limits distinctly shown, normalized weights and round budget validation |
| Live arena | Agent cards/status, logical round/phase, chronological arguments, threaded challenge/rebuttal, evidence expanders, tool results, revisions, pause/resume/cancel, connection/recovery state |
| Navigation viewport | Terrain, obstacles, start/goal, competing paths, violations, robot and legend; toggle routes, play/pause/scrub, speed control, initial vs revised paths |
| Results | Winner and verified route, raw metrics with units, normalized scores/weights, rejected paths/reasons, evidence-linked verdict, no-route/error state |
| Benchmark lab | Scenario/seed/arm selection, progress, results charts and actual per-run data, failures/overhead, export |
| History/replay | List/open saved runs, transcript/map/verdict, duplicate config; P2 advanced filtering and event replay controls |

State design: TanStack Query for REST saved resources and snapshot/results; Zustand for session-scoped live projection, editor state and playback. M4 owns `apply_event(snapshot,event)` reducer and typed SSE client. M2 owns map/simulation component props/contracts. On session switch clear stale projections; never mix different session IDs/attempts/revisions. Use runtime validation for SSE and explicit loading, empty, error, reconnect, failed, no-feasible and archive-pending states. Do not present invented progress percentages. Use actual round/phase/status. Client-side Konva; use requestAnimationFrame with verified path/step timing for animation, not client-side authoritative pathfinder. Invalid/stale routes may be displayed as rejected evidence, never as executable winning route.

Accessibility: color plus name/shape, readable units, keyboard controls, contrast, reduced motion and responsive layout. Render agent text safely as untrusted content; no unsafe HTML. Clearly label live versus recorded playback, modeled versus physical quantities, and illustrative versus actual results. Human intervention controls follow server permissions; show accepted/rejected/deferred status.

## 14. Benchmarking and scenario testing (shared engineering feature)

Goal: isolate the incremental value of debate, not manufacture a win over a weak baseline. M1 owns benchmark logic, M2 scenario/algorithm correctness, M3 job/persistence and M4 UI. Use identical task config and evaluation criteria across arms.

| Arm | Behavior |
|---|---|
| A: single agent | Same model/tool interface and mission-aligned objective; strong baseline, not deliberately weak |
| B: multi-agent without debate | Same initial candidates/roles as C; same eligibility, score and judge policy, no cross-agent discussion |
| C: multi-agent with debate | Equivalent initial candidates plus genuine challenge/rebuttal/refinement under budget |
| Optional deterministic reference | Exact/reference planner on small maps or planning-only baseline; distinguish from LLM baseline |

Run paired scenarios/seeds; reuse frozen initial proposals B/C where possible to isolate debate, record proposal-generation cost fairly for each arm. Same mission, robot, environment revision, metric definitions, normalization anchors, weights, provider/model where possible. Record any differences. Compare practical unrestricted budgets and budget-matched runs (e.g. allow single-agent iterative refinement with same token/tool budget) where feasible. LLM seed is not a guarantee of determinism; repeat trials. Count failures/timeouts, do not exclude them selectively. Compare raw metrics and mission score separately from total execution overhead.

Scenario presets: open grid, maze, narrow corridor, dense obstacles, mixed terrain, hazard/clearance trade-off, shortest-vs-least-turn/fastest trade-off, no-route and constrained-search-limit. P2 dynamic obstacle scenario separate from static benchmark. Seeded generators produce deterministic maps and scenario IDs; include small oracle-checkable fixtures. Initial suggested target 8 scenarios × 3 repeated trials × 3 arms = 72 runs, subject to real quota/time; smoke suite first. No claim target executed until logs exist.

Report: valid-solution rate, no-candidate rate, hard constraint violations, mission score, distance, time, turns, energy, clearance; paired initial→final and B→C improvement; accepted revisions; model/tool calls, nodes expanded, search time, total latency, tokens/cost if available, debate rounds. Mean/median, variation, sample size, confidence intervals if justified. Preserve raw per-run metrics, version hashes, scenario seeds, model config, failures and budgets. If no improvement, report that. Do not imply score improvement automatically means real-world safety improvement. Only actual experimental results may appear in final charts; synthetic fixtures must be unmistakably labeled.

## 15. Advanced features (P2; do not block P0/P1)

**Dynamic replanning:** During simulation, pause at legal cell; capture current cell/heading, completed checkpoints and remaining resource budgets. Add/remove obstacles or terrain as a new immutable environment revision. Validate robot position. Invalidate old-revision candidates for remaining mission, preserve them in history. Re-run navigation/debate/verification/judge from current state before resuming. If no route, stop safely in simulation and show reason. Do not teleport back to original start or reuse stale evidence. Repeated A* first, D* Lite optional.

**Human participation:** Authorized users challenge message/candidate, ask evidence, request round, pause/cancel. Validate target and phase; queue structured command with user ID, time, reason; process at safe graph boundary. Human content is untrusted, cannot disable mandatory constraints or budgets. Changing judge priorities or constraints creates a versioned evaluation/run. Manual selection may choose only eligible verified candidate and must be recorded separately from AI verdict. No overwriting audit trace.

**Replay/export:** Canonical history plus snapshots reproduces state without calling LLMs; scrub by round/event and preserve original/revised candidates. JSON exports config, evidence, messages, verdict, manifest and schema version; CSV flattens candidate/benchmark metrics with units/status; optional PDF summarizes map/mission/result/limitations. Bound export size or queue large reports. No secrets, private reasoning or unsupported numerical assertions. Saved configurations can be duplicated with fresh IDs. Compare only compatible metric versions or explicitly note differences.

## 16. Reliability, security and performance

| ID | Acceptance target (proposed; measure before claiming) |
|---|---|
| N01 | Ordinary state reads p95 <500 ms under controlled local concurrent-run test, excluding LLM calls |
| N02 | XADD-to-browser event delivery p95 <1s in stable local environment |
| N03 | Browser refresh/reconnect preserves canonical transcript and projection without duplicate logical events |
| N04 | No invalid, unverified or stale candidate selected or animated as executable |
| N05 | Job/archive retries do not create duplicate terminal records; failures preserve available partial trace |
| N06 | Bounded maps, agents, rounds, tokens, tools, concurrency, stream memory and export size |
| N07 | Typed contracts, testable modules, structured logs and reproducible setup |
| N08 | Accessible controls, readable units/contrast, reduced motion and explicit state/error indicators |

Authentication decision at G0; at minimum isolated session ownership and authorization, even in demo mode. If accounts enabled, use Argon2 password hash, secure short-lived tokens or HttpOnly cookies, explicit CORS origins, CSRF protection for cookie mutations, TLS in deployment, rate limiting and secure secret storage. Never expose model keys, MongoDB URI or Redis credentials in NEXT_PUBLIC variables. Sanitize logs, rendered agent text, tool args and user content. Validate finite numbers and payload sizes. Reject cross-session IDs. Define retention/deletion behavior for hot and archived data; do not silently delete user history. Use private DB networking or restricted credentials.

Failure handling: transient model/provider failures → bounded retries/fallback/degraded; malformed output → structured repair/rejection; search limit vs infeasible → typed distinction; worker failure → lease/checkpoint/reconcile or explicit partial failure; Redis/Mongo outage → retry/preserve unarchived evidence and disclose loss if unavoidable; browser disconnect → job continues and client replays. No successful archive flag before acknowledgment. No infinite retry loop or unbounded context growth.

## 17. Engineering standards and tests

- Backend: type annotations on public APIs; Pydantic validation at boundaries; pure domain functions separated from adapters; async I/O, process offload for heavy CPU; no module import side effects requiring external services; inject clients/model providers for tests. Structured logging, specific exceptions and safe error responses. Ruff and Pytest; prefer uv lockfile.
- Frontend: TypeScript strict, no unjustified `any`, generated API types, runtime event validation, small composable components, cleanup SSE subscriptions on unmount/session switch, consistent hooks/store responsibilities. ESLint/Prettier, pnpm lockfile. No provider secrets or duplicate business logic.
- Commits/PRs: bounded domain changes, requirement IDs and test evidence, review schema changes with consumers, do not commit `.env`, generated caches, secret-bearing logs or real private data. Keep `.env.example` placeholder-only. Avoid unrelated mass formatting.

### 17.1 Minimum test matrix

| Area | Required tests |
|---|---|
| Planning (M2) | start=goal; blocked start/goal; no route; bounds; 4/8 movement; corner cutting; weighted terrain; turns/heading; ordered checkpoints; clearance/footprint; budget limit; deterministic tie-breaking; A* vs Dijkstra/reference small maps |
| Verification (M2) | invalid coordinate, nonadjacent step, collision, diagonal edge, wrong goal/checkpoint, stale revision, insufficient clearance, time/energy violation, non-finite metric, cached evidence invalidation |
| Agents (M1) | configurable N; proposal isolation enforced by tools; malformed model/tool output; cross-session IDs denied; actual tool-issued candidates; valid evidence claims; unsupported claims marked/rejected |
| Debate (M1) | at least one rebuttal, genuine target/response links; refinement reverified; adaptive round request honored only within limits; convergence/timeout/failure; fewer than 2 proposals not successful debate |
| Judge (M1) | invalid path cannot win even with higher score; changed weights can alter ranking; fixed anchors; zero-range metric; tie; invalid candidate ID; no feasible outcome; explicit fallback |
| Backend (M3) | validation/auth, idempotent create/start, duplicate worker lease/fence, cooperative control, checkpoint recovery, archive outage/retry, no duplicate records, TTL after commit only |
| Streaming (M3/M4) | real Redis replay, Last-Event-ID, snapshot cursor, refresh, duplicates, stale cursor, disconnect, terminal closure, cross-owner access denied |
| UI (M4/M2) | editable configuration, valid/invalid map, actual tool/path events, role/color mapping, replay and reconnect, judge/result/no-route states, accessibility and responsive controls |
| Benchmark (all) | paired scenarios, frozen initial candidates B/C, fixed weights/anchors, failure included, actual raw data and summary consistency, repeatability manifest |

Use deterministic fake LLMs for CI and opt-in real-provider smoke tests. Integration tests use disposable Redis/MongoDB containers; mocks alone do not prove persistence/replay. Hypothesis property tests for path validity and cost invariants. Playwright end-to-end core journey, including browser refresh while running. Validate deployment ingress SSE timeout/buffering. CI must not spend model quota by default.

### 17.2 Definition of done

A feature is verified only when its actual integration works, schema and documentation updated, relevant unit/integration tests pass, failures handled, and reproducible evidence (test command, run ID or fixture) available. A mock UI, code-only module or planned feature is not completion. Competition release requires every C01–C07 and B01–B04 acceptance check plus reliable main workflow; if any bonus incomplete, explicitly report it rather than claiming full coverage.

## 18. Development sequence and integration gates

Implement a thin vertical slice early; do not build each subsystem in isolation until the deadline. No dates assumed because competition duration and teammate capacity are not specified.

| Gate | M1 | M2 | M3 | M4 | Shared acceptance |
|---|---|---|---|---|---|
| G0 contracts | agent/argument/judge schemas | world/robot/path/metric schemas | event/API/session schemas, local infra | UI props/event reducer fixtures | freeze wire types, default limits, commands, fixture IDs and auth mode |
| G1 foundation | provider adapter and agent factory | grid, Dijkstra/A*, independent verifier | FastAPI, Redis/Mongo and worker skeleton | workspace/config mock UI | importable modules, deterministic fixture, real deps health |
| G2 first vertical slice | two real agents, one rebuttal, judge | actual verified path tools | enqueue, stream, archive | configure/run/view verdict | real end-to-end run + refresh + saved transcript |
| G3 mandatory and bonuses | adaptive/evidence/refinement, benchmark A/B/C | all objective modes, scenarios, map/simulator | recovery, archive, batch runs | full arena, results, benchmark UI | C01–C07/B01–B04 verified; controlled experiments recorded |
| G4 competition readiness | reliability and model limits | algorithm regression tests | deployment/ingress/runbook | polish and end-to-end UX | real-provider smoke, actual benchmark charts, replay backup, demo rehearsal |
| G5 stretch | human processing | replan | intervention/export persistence | controls/replay/export | only after G3/G4 stable; explicit no-regression tests |

All teammates agree on shared fixture for initial session, proposals, evidence IDs, rebuttal, verdict and archive. M1 can use fake tools initially; M2 tests pure engine; M3 fake workflow emits real Redis events; M4 builds against fixtures then swaps to real API. Replace mocks in integrated production path. Use weekly/milestone workload check (cadence adapt to actual deadline); redistribute integration tasks when needed. No teammate is solely responsible for testing/research.

## 19. Local development, configuration and deployment

Proposed local Docker Compose services: `frontend`, `api`, `worker`, `redis`, `mongodb`; optional separate benchmark worker later. API and worker use same backend build/code. Use health checks and explicit dependencies; wait/retry service startup. Prefer reproducible locked dependencies. Actual commands must be documented after inspecting repository; do not invent executable scripts. Typical targets to establish: dependency install via uv/pnpm, compose up, backend tests/lint, frontend lint/typecheck/tests/build, schema generation, seed demo scenarios, opt-in real-provider smoke.

| Env variable (proposed) | Scope |
|---|---|
| `REDIS_URL`, `MONGODB_URI`, `DB_NAME` | backend only |
| `GROQ_API_KEY`, `GEMINI_API_KEY`, `LLM_MODEL_ID` | backend only, model profile configurable |
| `JWT_SECRET`, `CORS_ORIGINS` | backend auth/security |
| `MAX_AGENTS`, `MAX_ROUNDS`, `JOB_TIMEOUT`, worker/provider concurrency caps | backend limits |
| `REDIS_ARCHIVE_TTL`, `SSE_HEARTBEAT` | backend retention and stream settings |
| `NEXT_PUBLIC_API_BASE_URL` | frontend public API endpoint only |

Deployment proposal: Vercel frontend; persistent FastAPI API and Python worker on Railway/Render or equivalent; MongoDB Atlas and compatible Redis hosting. These are options, not verified commitments. Check current pricing, connection/request duration, worker support, Redis persistence/checkpointer capability, quotas and SSE through real proxy. Prefer persistent API process for streaming. Reconnection must tolerate infrastructure termination. Do not deploy long agent execution inside serverless request lifecycle.

Observability: log request/session/attempt/job/candidate/evidence IDs, safe provider error codes, model/tool latency, token count when available, queue depth, worker health, stream lag, active SSE clients, Redis memory, archive-pending count and Mongo failures. Health endpoints distinguish liveness/readiness. Record test environment for NFR metrics. Runbook should describe restarting worker, recovering/reconciling sessions, inspecting trace, retrying archival, running benchmarks and handling Redis failure. Keep a saved, labeled real execution replay for competition network failure; never pass replay off as live.

## 20. Competition release checklist and demo narrative

- C01–C07: independent specialized agents, actual algorithm tools, real rebuttal, verified results, AI judge, complete durable trace, single-agent comparison.
- B01–B04: bounded adaptive debate, evidence-linked rebuttal, dynamic priorities, diverse reproducible scenarios.
- Differentiators: configurable roles/count, evidence-driven candidate evolution, three-arm experimental comparison, interactive simulation and reconnect-safe live arena.
- Demonstrate a mission with conflicting objectives (e.g. shorter path has more turns and greater modeled travel time), show actual verified evidence, a genuine challenge and rebuttal, revised candidate if one is found, judge ranking and selected valid route. Do not invent a bad route from a planner that correctly enforces constraints; use labeled injected invalid test case if demonstrating rejection.
- Show actual benchmark results and overhead, including cases where debate adds no value. Optional replan only if reliable. A recorded replay fallback must be clearly labeled. Six-minute narrative is proposed; adapt to official presentation rules.

## 21. Decisions, unknowns and maintenance

Agreed architecture: Next.js frontend only; full Python/FastAPI backend; LangGraph/LangChain agents; deterministic Python tools; Redis live state/streams; MongoDB permanent archive; FastAPI SSE; four functional engineering owners (section 3). Do not revert to two backends, PostgreSQL or evaluation-only teammate without explicit team decision.

Proposed, not validated: Python/model versions, Groq/Gemini access and limits, ARQ/checkpointer compatibility, provider/hosting choices, auth mode, grid/agent/round/tool limits, score anchors/tolerance, robot geometry/energy assumptions, replay retention, exact event/API field names, benchmark sample size, competition deadline and individual capacity. Freeze G0 choices with owners and record actual versions. No real source repository, implementation status or measured results were available when this file was written.

Maintain this file alongside code when agreed requirements or contracts change. Keep a short decision record for material changes (date, rationale, affected IDs, owner, migration/test plan). Avoid dumping generated code or full transcripts into instructions. If instructions grow, move detailed subsystem contracts into domain-specific Markdown files and link them from here, keeping the repository-wide invariants and required reading explicit.

## 22. Backend integration reference

The checked-in [OpenAPI schema](./contracts/openapi.json),
[event schema](./contracts/events.schema.json), and
[frontend integration guide](./docs/FRONTEND_API_INTEGRATION.md) record the implemented
`/api/v1` contract. Account sessions are required and independent from debate execution.
The platform freezes a concrete grid and the existing `MissionConstraints` in each
run, uses the existing engine ports, and publishes terminal events after MongoDB
manifest commit. Deployment keeps the Redis 7.4 service and uses the ARQ-compatible
redis-py series in the backend lockfile. The integration guide records currently
supported navigation constraints and operational limits.
