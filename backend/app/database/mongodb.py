"""Async MongoDB connection management using PyMongo's native AsyncMongoClient."""

import asyncio
import logging
from typing import Any

from fastapi import Request
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.core.config import Settings

logger = logging.getLogger(__name__)


def create_mongodb_client(settings: Settings) -> AsyncMongoClient[dict[str, Any]]:
    """Create a configured PyMongo AsyncMongoClient without hardcoding credentials."""
    return AsyncMongoClient(
        settings.mongodb_uri.get_secret_value(),
        connectTimeoutMS=settings.mongodb_connect_timeout_ms,
        serverSelectionTimeoutMS=settings.mongodb_server_selection_timeout_ms,
        appname=settings.app_name,
        tz_aware=True,
    )


def get_mongodb_database(
    client: AsyncMongoClient[dict[str, Any]],
    database_name: str,
) -> AsyncDatabase[dict[str, Any]]:
    """Return a handle to the configured MongoDB application database."""
    return client[database_name]


async def verify_mongodb_connection(
    client: AsyncMongoClient[dict[str, Any]],
    timeout_s: float,
) -> bool:
    """Verify MongoDB reachability and authentication using the admin ping command."""
    try:
        response = await asyncio.wait_for(
            client.admin.command("ping"),
            timeout=timeout_s,
        )
    except (TimeoutError, PyMongoError, OSError) as exc:
        logger.warning("MongoDB ping failed: %s", type(exc).__name__)
        return False
    return response.get("ok") == 1


async def close_mongodb_client(client: AsyncMongoClient[dict[str, Any]]) -> None:
    """Close the MongoDB client and release connection pools."""
    await client.close()


def get_mongo_client(request: Request) -> AsyncMongoClient[dict[str, Any]]:
    """FastAPI dependency returning the application-scoped AsyncMongoClient."""
    client: AsyncMongoClient[dict[str, Any]] | None = getattr(
        request.app.state,
        "mongodb_client",
        None,
    )
    if client is None:
        raise RuntimeError("MongoDB client has not been initialized.")
    return client


def get_mongo_database(request: Request) -> AsyncDatabase[dict[str, Any]]:
    """FastAPI dependency returning the application-scoped MongoDB database handle."""
    database: AsyncDatabase[dict[str, Any]] | None = getattr(
        request.app.state,
        "mongodb_database",
        None,
    )
    if database is None:
        raise RuntimeError("MongoDB database has not been initialized.")
    return database
