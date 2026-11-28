"""Integration tests against real MongoDB and Redis instances."""

import httpx

from app.core.config import get_settings
from app.core.lifespan import lifespan
from app.database.mongodb import verify_mongodb_connection
from app.database.redis import verify_redis_connection
from app.main import create_app


async def test_live_lifespan_database_connectivity_and_health_endpoints() -> None:
    """Verify full startup, live MongoDB/Redis pings, HTTP health routes, and shutdown."""
    get_settings.cache_clear()
    settings = get_settings()
    app = create_app(settings)

    async with lifespan(app):
        assert app.state.ready is True
        assert app.state.mongodb_client is not None
        assert app.state.mongodb_database is not None
        assert app.state.mongodb_database.name == settings.mongodb_database
        assert app.state.redis_client is not None

        assert await verify_mongodb_connection(app.state.mongodb_client, timeout_s=5.0) is True
        assert await verify_redis_connection(app.state.redis_client, timeout_s=5.0) is True

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            root_resp = await client.get("/")
            health_resp = await client.get("/health")
            ready_resp = await client.get("/health/ready")
            docs_resp = await client.get("/docs")
            openapi_resp = await client.get("/openapi.json")

        assert root_resp.status_code == 200
        assert root_resp.json() == {
            "name": "RoboDebate",
            "version": "0.1.0",
            "status": "running",
        }

        assert health_resp.status_code == 200
        assert health_resp.json() == {"status": "ok"}

        assert ready_resp.status_code == 200
        assert ready_resp.json() == {
            "status": "ready",
            "services": {
                "mongodb": "connected",
                "redis": "connected",
            },
        }

        assert docs_resp.status_code == 200
        assert openapi_resp.status_code == 200

    assert app.state.ready is False
    assert app.state.mongodb_client is None
    assert app.state.redis_client is None
