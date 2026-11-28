# RoboDebate (SYNAPSE)

Configurable multi-agent AI decision-making laboratory for simulated robotic navigation.

For complete architectural specifications, functional ownership, and project requirements, see [AGENTS.md](./AGENTS.md).

## Architecture Summary

- **Frontend:** Next.js and TypeScript *(intentionally not initialized here; assigned to another teammate)*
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
├── compose.yaml              # FastAPI backend, MongoDB, and Redis services
├── frontend/                 # Reserved for Next.js frontend (not yet initialized)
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

Copy the root `.env.example` to `.env` before starting the stack. Docker Compose reads `.env` and passes all required application and database settings into the `backend`, `mongodb`, and `redis` containers.

> Inside the Docker network, `backend` connects to `mongodb:27017` and `redis:6379`.
> Do not commit `.env` to Git.

## Quick Start (Docker Compose)

From the repository root:

```bash
# Configure environment variables
cp .env.example .env

# Build and start the complete backend infrastructure
docker compose up --build -d

# Check service status
docker compose ps

# View backend logs
docker compose logs -f backend
```

Once healthy, the backend listens on `http://localhost:8000` (with Uvicorn `--reload` watching bind-mounted `backend/app` and `backend/tests`).

## Available Endpoints & Documentation

- **API Root:** `http://localhost:8000`
- **Swagger UI:** `http://localhost:8000/docs`
- **ReDoc:** `http://localhost:8000/redoc`
- **OpenAPI JSON:** `http://localhost:8000/openapi.json`
- **Liveness:** `http://localhost:8000/health`
- **Readiness (checks live MongoDB & Redis):** `http://localhost:8000/health/ready`

## Common Container Commands

From the repository root:

```bash
# Run backend tests
docker compose exec backend uv run --no-sync pytest

# Run backend linting
docker compose exec backend uv run --no-sync ruff check .

# Open a backend container shell
docker compose exec backend sh

# Rebuild after dependency changes (pyproject.toml / uv.lock)
docker compose up --build -d backend

# Restart the backend
docker compose restart backend

# Stop services without deleting database data
docker compose down
```

*(Never run `docker compose down -v` unless you intentionally want to wipe persistent MongoDB and Redis volumes.)*
