# RoboDebate (SYNAPSE)

Configurable multi-agent AI decision-making laboratory for simulated robotic navigation.

For complete architectural specifications, functional ownership, and project requirements, see [AGENTS.md](./AGENTS.md).

## Architecture Summary

- **Frontend:** Vite, React 19, and TypeScript (hot-reload development server on port 3000)
- **Backend:** Python 3.12 + FastAPI modular monolith (`backend/`) running in Docker with Uvicorn hot reloading
- **Persistent Storage:** MongoDB (`mongo:8.0`) with persistent Docker volume
- **Live Execution State & Queues:** Redis (`redis:7.4-alpine`) with AOF persistence, `noeviction` policy, and persistent Docker volume

## Repository Structure

```text
SYNAPSE/
├── AGENTS.md                 # Project specification and architecture baseline
├── README.md                 # Local development setup instructions
├── .gitignore
├── .env.example              # Single root environment template for Docker Compose
├── compose.yaml              # Frontend, FastAPI backend, MongoDB, and Redis services
├── frontend/                 # Vite + React 19 TypeScript application + Dockerfile
├── backend/
│   ├── Dockerfile            # Python 3.12 + uv container image
│   ├── .dockerignore
│   ├── pyproject.toml        # Python dependencies, pytest, and ruff configuration
│   ├── uv.lock               # Locked backend dependencies
│   ├── .python-version       # Pinned Python 3.12
│   ├── app/
│   │   ├── main.py           # FastAPI app factory and entry point
│   │   ├── core/             # Settings, lifespan, logging
│   │   ├── api/              # API router and route handlers
│   │   ├── database/         # MongoDB and Redis async client connections
│   │   └── ...               # Empty module packages reserved for feature owners
│   └── tests/
│       ├── unit/
│       └── integration/
```

## Prerequisites

- **Docker** and **Docker Compose** (Docker Desktop, OrbStack, or Docker Engine + Compose v2)

Python, `uv`, MongoDB, and Redis do **not** need to be installed directly on the host machine when using the Docker Compose workflow.

## Environment Configuration

Copy the root `.env.example` to `.env` before starting the stack (safe local defaults are also built into `compose.yaml` if omitted). Docker Compose reads `.env` and passes required application and database settings into the `frontend`, `backend`, `mongodb`, and `redis` containers.

> Inside the Docker network, `backend` connects to `mongodb:27017` and `redis:6379`.
> Do not commit `.env` to Git.

## Quick Start (Docker Compose)

From the repository root:

```bash
# Configure environment variables
cp .env.example .env

# Build and start the complete RoboDebate stack (frontend, backend, mongodb, redis)
docker compose up --build -d

# Check service status
docker compose ps

# View logs
docker compose logs -f frontend backend
```

Once healthy, the frontend listens on `http://localhost:3000` (with Vite HMR watching bind-mounted `frontend/src`, `frontend/public`, and root Vite/TS configs) and the backend listens on `http://localhost:8000` (with Uvicorn `--reload` watching bind-mounted `backend/app` and `backend/tests`).

## Available Endpoints & Documentation

- **Frontend UI:** `http://localhost:3000`
- **API Root:** `http://localhost:8000`
- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`
- **OpenAPI JSON:** `http://localhost:8000/openapi.json`
- **Liveness:** `http://localhost:8000/health`
- **Readiness (checks live MongoDB & Redis):** `http://localhost:8000/health/ready`

## Common Container Commands

From the repository root:

```bash
# Run frontend TypeScript check
docker compose exec frontend npm run lint

# Run backend tests
docker compose exec backend uv run --no-sync pytest

# Run backend linting
docker compose exec backend uv run --no-sync ruff check .

# Open a container shell
docker compose exec backend sh

# Rebuild after dependency changes (frontend package-lock.json or backend pyproject.toml / uv.lock)
docker compose up --build -d frontend backend

# Restart services
docker compose restart frontend backend

# Stop services without deleting database data
docker compose down
```

*(Never run `docker compose down -v` unless you intentionally want to wipe persistent MongoDB and Redis volumes.)*
