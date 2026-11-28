"""Unit tests for backend configuration, health endpoints, and lifespan cleanup."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings, sanitize_connection_target
from app.core.lifespan import lifespan
from app.main import create_app


def _test_settings(**overrides: object) -> Settings:
    """Create isolated settings without reading any local .env file."""
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def test_sanitize_connection_target_strips_credentials() -> None:
    """Database credentials must never appear in sanitized log targets."""
    mongo_target = sanitize_connection_target(
        "mongodb://admin_user:super_secret_pw@mongodb:27017/robodebate?authSource=admin"
    )
    redis_target = sanitize_connection_target("redis://:redis_secret_pw@redis:6379/0")

    assert mongo_target == "mongodb://mongodb:27017/robodebate"
    assert "super_secret_pw" not in mongo_target
    assert "admin_user" not in mongo_target

    assert redis_target == "redis://redis:6379/0"
    assert "redis_secret_pw" not in redis_target


def test_settings_parsing_defaults_and_validation() -> None:
    """Verify default values, CORS validation, URI checks, and log normalization."""
    settings = _test_settings(
        log_level="debug",
        cors_origins="http://localhost:3000, http://127.0.0.1:3000",
    )

    assert settings.app_name == "RoboDebate"
    assert settings.app_title == "RoboDebate API"
    assert settings.log_level == "DEBUG"
    assert settings.mongodb_database == "robodebate"
    assert settings.cors_origins == ["http://localhost:3000", "http://127.0.0.1:3000"]

    with pytest.raises(ValidationError, match="Wildcard"):
        _test_settings(cors_origins=["*"])

    with pytest.raises(ValidationError, match="MONGODB_URI"):
        _test_settings(mongodb_uri="http://invalid:27017")

    with pytest.raises(ValidationError, match="REDIS_URL"):
        _test_settings(redis_url="http://invalid:6379")


async def test_root_liveness_and_openapi_endpoints() -> None:
    """Verify GET /, GET /health, and OpenAPI documentation routes."""
    app = create_app(_test_settings())
    assert app.title == "RoboDebate API"
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        root_resp = await client.get("/")
        health_resp = await client.get("/health")
        docs_resp = await client.get("/docs")
        redoc_resp = await client.get("/redoc")
        schema_resp = await client.get("/openapi.json")

    assert root_resp.status_code == 200
    assert root_resp.json() == {
        "name": "RoboDebate",
        "version": "0.1.0",
        "status": "running",
    }

    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    assert docs_resp.status_code == 200
    assert redoc_resp.status_code == 200
    assert schema_resp.status_code == 200
    schema = schema_resp.json()
    assert schema["info"]["title"] == "RoboDebate API"
    assert "/health/ready" in schema["paths"]


async def test_readiness_returns_503_when_dependencies_uninitialized() -> None:
    """Readiness endpoint must return sanitized 503 if clients are not initialized."""
    app = create_app(_test_settings())
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/health/ready")

    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "services": {
            "mongodb": "unavailable",
            "redis": "unavailable",
        },
    }


async def test_readiness_reports_partial_outage_without_leaking_secrets() -> None:
    """Readiness endpoint distinguishes healthy vs unavailable services cleanly."""
    app = create_app(
        _test_settings(
            mongodb_uri="mongodb://user:secret_pass@mongodb:27017/robodebate?authSource=admin",
            redis_url="redis://:redis_secret@redis:6379/0",
        )
    )
    app.state.mongodb_client = object()
    app.state.redis_client = object()

    transport = httpx.ASGITransport(app=app)
    with (
        patch("app.api.routes.health.verify_mongodb_connection", new=AsyncMock(return_value=True)),
        patch("app.api.routes.health.verify_redis_connection", new=AsyncMock(return_value=False)),
    ):
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            resp = await client.get("/health/ready")

    assert resp.status_code == 503
    assert resp.json() == {
        "status": "not_ready",
        "services": {
            "mongodb": "connected",
            "redis": "unavailable",
        },
    }
    assert "secret_pass" not in resp.text
    assert "redis_secret" not in resp.text


async def test_lifespan_closes_mongodb_if_redis_startup_fails() -> None:
    """Partial startup failure must close already-initialized clients."""
    app = create_app(_test_settings())
    fake_mongo = AsyncMock()
    fake_redis_pool = AsyncMock()
    fake_redis = AsyncMock()

    with (
        patch("app.core.lifespan.create_mongodb_client", return_value=fake_mongo),
        patch("app.core.lifespan.verify_mongodb_connection", new=AsyncMock(return_value=True)),
        patch("app.core.lifespan.get_mongodb_database", return_value=object()),
        patch("app.core.lifespan.create_redis_pool", return_value=fake_redis_pool),
        patch("app.core.lifespan.create_redis_client", return_value=fake_redis),
        patch("app.core.lifespan.verify_redis_connection", new=AsyncMock(return_value=False)),
        patch("app.core.lifespan.close_redis_client", new=AsyncMock()) as close_redis_mock,
        patch("app.core.lifespan.close_mongodb_client", new=AsyncMock()) as close_mongo_mock,
        pytest.raises(RuntimeError, match="Redis unavailable"),
    ):
        async with lifespan(app):
            pass

    close_redis_mock.assert_awaited_once_with(fake_redis, fake_redis_pool)
    close_mongo_mock.assert_awaited_once_with(fake_mongo)
    assert app.state.ready is False
    assert app.state.mongodb_client is None
    assert app.state.redis_client is None
