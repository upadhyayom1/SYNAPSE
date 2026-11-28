"""Infrastructure health, liveness, readiness, and root metadata endpoints."""

import asyncio
from typing import Literal

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.database.mongodb import verify_mongodb_connection
from app.database.redis import verify_redis_connection

router = APIRouter(tags=["Infrastructure"])

ServiceStatus = Literal["connected", "unavailable"]


class RootResponse(BaseModel):
    """Basic application metadata returned by GET /."""

    name: str
    version: str
    status: Literal["running"]


class LivenessResponse(BaseModel):
    """Lightweight liveness payload returned by GET /health."""

    status: Literal["ok"]


class ServiceReadiness(BaseModel):
    """Sanitized status of required infrastructure dependencies."""

    mongodb: ServiceStatus
    redis: ServiceStatus


class ReadinessResponse(BaseModel):
    """Readiness payload returned by GET /health/ready."""

    status: Literal["ready", "not_ready"]
    services: ServiceReadiness


@router.get("/", response_model=RootResponse, summary="Application information")
async def get_root(request: Request) -> RootResponse:
    """Return basic application identity and running status."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    return RootResponse(
        name=settings.app_name,
        version=settings.app_version,
        status="running",
    )


@router.get("/health", response_model=LivenessResponse, summary="Liveness check")
async def health_live() -> LivenessResponse:
    """Confirm that the FastAPI process is alive and responsive."""
    return LivenessResponse(status="ok")


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ReadinessResponse,
            "description": "One or more required infrastructure services are unavailable.",
        }
    },
    summary="Readiness check",
)
async def health_ready(request: Request) -> ReadinessResponse | JSONResponse:
    """Verify live connectivity to MongoDB and Redis."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    mongodb_client = getattr(request.app.state, "mongodb_client", None)
    redis_client = getattr(request.app.state, "redis_client", None)

    mongo_timeout_s = max(
        settings.mongodb_connect_timeout_ms,
        settings.mongodb_server_selection_timeout_ms,
    ) / 1000.0
    redis_timeout_s = max(
        settings.redis_connect_timeout_s,
        settings.redis_socket_timeout_s,
    )

    mongo_check = (
        verify_mongodb_connection(mongodb_client, timeout_s=mongo_timeout_s)
        if mongodb_client is not None
        else asyncio.sleep(0, result=False)
    )
    redis_check = (
        verify_redis_connection(redis_client, timeout_s=redis_timeout_s)
        if redis_client is not None
        else asyncio.sleep(0, result=False)
    )

    mongo_ok, redis_ok = await asyncio.gather(mongo_check, redis_check)

    services = ServiceReadiness(
        mongodb="connected" if mongo_ok else "unavailable",
        redis="connected" if redis_ok else "unavailable",
    )

    if mongo_ok and redis_ok:
        return ReadinessResponse(status="ready", services=services)

    payload = ReadinessResponse(status="not_ready", services=services)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload.model_dump(),
    )

