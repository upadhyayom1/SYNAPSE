# RoboDebate frontend API integration

Use the [OpenAPI contract](../contracts/openapi.json) for REST types and the
[event contract](../contracts/events.schema.json) for SSE. The
[examples](../contracts/examples.json) are generated from the server's Pydantic
models. This repository does not currently generate TypeScript as part of its
frontend build. The backend changes leave the Vite application intact.

## Accounts

Use `credentials: "include"` on browser requests to the API. Register or log in
to receive a user, a safe login-session summary, and `csrfToken`. The server
sets an HttpOnly `robodebate_session` cookie. After reload, get a fresh
`csrfToken` from `GET /api/v1/auth/me`. Send it as `X-CSRF-Token` for every
authenticated mutation. The browser supplies the trusted `Origin`. SameSite
is Lax, so use the same site in deployed browser URLs, preferably via a
same-origin reverse proxy. In local development use `localhost` for both
origins or use `127.0.0.1` consistently.

Logout and revoke invalidate login access and terminate open streams at their
next authentication check. Existing jobs run independently. Password change
rotates the login cookie and CSRF token. GET profile and account usage require
authentication. Email verification and password reset are unavailable.

## Configure a run

Fetch capabilities, scenarios, saved maps and agent presets. A saved map is
a grid with a versioned head. Its PUT requires `expectedRevision` and returns
a new immutable revision. Presets accept the existing `AgentConfig` schema.
Resolve preset selections into the debate's `agents` array.

A run accepts either `environment.grid` or `environment.mapId` with an
explicit `mapRevision`. Both forms supply `environment.mission`. Movement modes
must agree, and the mission revision must match the saved revision. Coordinates
use `{"row": 0, "col": 0}`. The worker receives a frozen copy of the grid, mission,
agents, judge and budgets. Capabilities report worker heartbeats and credentials
presence separately. Navigation validate, preview and simulate use the same
grid adapter without model calls. Simulation returns the route and its modeled
verification metrics.

## Create, start and reconnect

1. POST `/api/v1/debates` with `Idempotency-Key`. Save the returned `sessionId`.
   Reuse the key for a retry of the same validated body. The create receipt
   describes the original creation even when the run has since advanced.
2. GET `/api/v1/debates/{sid}/state`. Apply this projection once. Keep its
   `stateVersion` for controls and its `cursor` for SSE.
3. Open an EventSource and dispatch custom event names from the schema.
4. POST `/api/v1/debates/{sid}/start` with `{"expectedVersion": ...}` and a
   new idempotency key for the start command. A `202` acknowledges queue intent.
   `execution.claimed` confirms the worker started. Repeat the same start
   request with the same key after a transport failure.

```typescript
const base = `${apiOrigin}/api/v1/debates/${sid}`;
const snapshotResponse = await fetch(`${base}/state`, {
  credentials: "include",
});
const snapshot = await snapshotResponse.json();

const events = new EventSource(
  `${base}/stream?after=${encodeURIComponent(snapshot.cursor)}`,
  { withCredentials: true },
);

events.addEventListener("path.verified", (event) => {
  applyVerifiedPath(JSON.parse(event.data), event.lastEventId);
});

for (const kind of ["debate.completed", "debate.failed", "debate.cancelled"]) {
  events.addEventListener(kind, () => {
    events.close();
    void refetchResults();
  });
}

events.addEventListener("stream.reset", () => {
  events.close();
  void refetchStateAndHistory();
});
```

The SSE header `Last-Event-ID` takes precedence over `after`. Track Redis
cursor tuples numerically and deduplicate by logical `eventId`. Heartbeats
are SSE comments. A bad or expired cursor yields `409 STREAM_RESET_REQUIRED`
before streaming, or `stream.reset` after streaming starts. Refetch state
and events. A native EventSource error does not expose the status, so fetch
the snapshot to determine whether to reconnect or switch to archived history.
The server returns `204` when a terminal cursor has already been consumed.

Project updates by attempt and revision. The snapshot contains current round,
candidate summaries, bounded recent message references and a verdict when
available. Follow the event history cursor until `hasMore` is false to load the full
transcript. Committed runs serve replay from MongoDB even while their Redis
state is retained. The `traceComplete` field reports archive completeness. Use the candidate
and evidence endpoints for navigation records. While running, these return
the corresponding public engine events. After commit they return the typed
canonical candidate or evidence record.

## Controls and results

Send pause, resume and cancel with a current lifecycle version and one
idempotency key per action. A conflict reports the current status and version
when available. Pause moves through `PAUSING` to acknowledged `PAUSED`.
Resume queues the same attempt and its saved checkpoint. Cancellation is
cooperative. Active statuses include `CREATED`, `QUEUED`, `RUNNING`,
`PAUSING`, `PAUSED`, `CANCELLING`, `FINALIZING` and `ARCHIVE_PENDING`.
Terminal statuses are `COMPLETED`, `CANCELLED` and `FAILED`; terminal
notifications are sent after durable archive commit.

Challenge and round-request accept structured reasons and references. A
`202` indicates delivery intent; watch `intervention.resolved` for the
engine's disposition. A human override is stored separately from the
original judge verdict and can select only a ranked eligible candidate.
Replan creates a new linked, startable run from an explicitly newer
environment. Rerun uses the frozen original geometry and starts with a
fresh ID and cursor.

Results return `409 RESULT_NOT_READY` before commit. A committed failure may
have a partial canonical result or `null` when execution never started. Read
`traceComplete`, `errorCode` and the engine's verdict, status and stop reason
before rendering a result as successful. The archive retains canonical
pre-finalization events and the committed status. Archive progress and the
post-commit terminal SSE notification belong to the live transport stream.
History remains readable when the hot stream expires.

Use `limit`, `cursor`, `hasMore` and `nextCursor` for REST lists. Cursors are
opaque and scoped to the owner, query and run. A page filtered by nonterminal
status can be empty with `hasMore: true`. Download JSON or CSV from
`/api/v1/debates/{sid}/export?format=json|csv` after commit.

## Benchmarks

POST a benchmark with one or more scenarios and an idempotency key. Prefer
explicit seeds and use the same grid, mission, weights and anchors across
comparison arms. A dedicated worker runs single-agent baseline, independent
multi-agent proposals and full debate. Use benchmark detail or state for
lifecycle, and stream or page benchmark events for progress. Trial-level
engine events carry the trial session ID in their body. The Redis cursor
belongs to the parent benchmark stream. The benchmark terminal event carries
the parent ID. Read archived comparisons and paginate trial metrics after
commit. Exports include the archive and event replay.

## Route inventory

All paths in the table are relative to `/api/v1`. The infrastructure root,
health, readiness and documentation operations remain at the server root.

| Resource | Operations |
|---|---|
| Accounts | POST `/auth/register`, `/auth/login`, `/auth/logout`, `/auth/logout-all`; GET `/auth/me`, `/auth/sessions`; DELETE `/auth/sessions/{authSessionId}` |
| User | GET and PATCH `/users/me`; POST `/users/me/password`; GET `/users/me/usage` |
| Discovery | GET `/capabilities`, `/scenarios`, `/scenarios/{scenarioId}` |
| Maps and presets | GET and POST `/maps`, `/agent-presets`; GET, PUT and DELETE by ID |
| Navigation | POST `/navigation/validate`, `/navigation/preview`, `/navigation/simulate` |
| Debate | GET and POST `/debates`; GET, PATCH and DELETE `/debates/{sid}` |
| Debate controls | POST `/debates/{sid}/start`, `/pause`, `/resume`, `/cancel`, `/rerun`, `/replan`, `/challenge`, `/round-request`, `/override` under the run |
| Debate history | GET `/debates/{sid}/state`, `/stream`, `/events`, `/results`, `/candidates/{candidateId}`, `/evidence/{evidenceId}`, `/export` under the run |
| Benchmarks | GET and POST `/benchmarks`; GET `/benchmarks/{sid}`; POST `/benchmarks/{sid}/cancel`; GET `/state`, `/stream`, `/events`, `/trials`, `/export` under the run |

Errors have the JSON shape
`{"error":{"code":"RESULT_NOT_READY","message":"…","requestId":"…","details":null}}`.
Use `X-Request-ID` to correlate failures. A `401` means sign-in is required,
`403` rejects origin or CSRF, `404` covers missing and foreign resources,
`409` is a state, revision or idempotency conflict, `422` is invalid input,
`429` indicates admission or rate limits, and `503` indicates unavailable
storage or recovery. Honor `Retry-After` when present.
