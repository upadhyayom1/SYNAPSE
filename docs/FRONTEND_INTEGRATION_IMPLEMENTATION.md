# Frontend integration implementation

## Architecture and Preserved UI Baseline

The frontend preserves the complete Obsidian & Brass Clockwork Laboratory UI from `HEAD` (`TopBar`, `OverviewDashboard`, `MissionLab`, `TacticalGrid`, `AgentCommandCentre`, `DebateChamber`, `JudgeDebriefPanel`, `DebateArchive`, `BenchmarksView`, `AgentRegistry`, `SettingsView`, `ClockworkScene`, `MapArt`, `RobotSprite`, `TacticalRobots`) and layers typed FastAPI, Redis SSE, and MongoDB integration cleanly underneath without replacing or hiding any interactive arena tools.

## Integration Modules

| Module | Purpose |
|---|---|
| `frontend/src/api/client.ts` | Authenticated `fetch` client (`credentials: "include"`, `X-CSRF-Token`, idempotency `MutationKeys`, normalized `ApiError`, file download helper) |
| `frontend/src/api/types.ts` | Generated OpenAPI & SSE schema helper types from `frontend/src/contracts/generated/*` |
| `frontend/src/api/live.ts` | `LiveConnection` SSE stream manager with Ajv event validation, 128-bit Redis cursor comparison, scope guards, deduplication, and reconnect recovery |
| `frontend/src/api/mappers.ts` | Bidirectional adapters between backend contracts (`DebateInput`, `GridConfig`, `JudgeWeights`, `DebateResult`, SSE `Projection`) and UI state (`SimulationResult`, `MissionRecord`) |
| `frontend/src/api/backend.ts` | Typed service methods for accounts/sessions, capabilities, scenarios, saved maps CRUD, agent presets CRUD, Python navigation validate/preview, debates CRUD/controls/interventions/override/export, and multi-arm benchmarks |
| `frontend/src/components/ClockworkAuthScreen.tsx` | Obsidian/Brass sign-in & registration observatory screen with optional offline algorithm demo access |

## Proxy and Contract Generation

- Vite dev server proxies `/api` to `API_PROXY_TARGET` (`http://localhost:8000` locally, `http://backend:8000` in Docker Compose), keeping browser cookies and `Origin` same-site on port `3000`.
- `npm run contracts` / `npm run contracts:check` regenerates and validates TypeScript types and runtime JSON schemas from `contracts/openapi.json`, `contracts/events.schema.json`, and `contracts/examples.json`.
