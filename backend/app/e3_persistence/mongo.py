"""Async MongoDB client lifecycle for the FastAPI application."""

import logging
from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request, status
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings


logger = logging.getLogger(__name__)


class MongoConnectionManager:
    """Owns one optional async MongoDB client for an application lifespan."""

    def __init__(
        self,
        settings: Settings,
        client_factory: Callable[..., Any] = AsyncMongoClient,
    ) -> None:
        self._settings = settings
        self._client_factory = client_factory
        self._client: Any | None = None
        self._database: AsyncDatabase[dict[str, Any]] | None = None
        self._indexes_ready = False

    @property
    def configured(self) -> bool:
        return bool(self._settings.mongodb_uri)

    @property
    def database(self) -> AsyncDatabase[dict[str, Any]] | None:
        return self._database

    @property
    def client(self) -> Any | None:
        return self._client

    @property
    def indexes_ready(self) -> bool:
        return self._indexes_ready

    def mark_indexes_ready(self, ready: bool) -> None:
        self._indexes_ready = ready

    async def start(self) -> None:
        """Create a client only when configured; connectivity is checked separately."""
        if not self.configured:
            return
        if self._client is not None:
            raise RuntimeError("MongoDB connection manager has already been started")
        self._client = self._client_factory(
            self._settings.mongodb_uri,
            serverSelectionTimeoutMS=self._settings.mongodb_connect_timeout_ms,
            tz_aware=True,
        )
        self._database = self._client[self._settings.mongodb_database]

    async def ping(self) -> None:
        """Raise when unconfigured or unreachable; never imply readiness without a ping."""
        if self._database is None:
            raise RuntimeError("MongoDB is not configured")
        await self._database.command("ping")

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None
            self._database = None
            self._indexes_ready = False


async def get_database(request: Request) -> AsyncDatabase[dict[str, Any]]:
    """FastAPI dependency for future database-backed endpoints."""
    manager: MongoConnectionManager = request.app.state.mongo
    if manager.database is None:
        logger.warning("Database-backed request unavailable: category=mongodb_unconfigured")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database-backed features are unavailable because MongoDB is not configured.",
        )
    if not manager.indexes_ready:
        logger.warning("Database-backed request unavailable: category=mongodb_indexes_not_ready")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database-backed features are unavailable until index readiness is verified.",
        )
    return manager.database


async def database_readiness(manager: MongoConnectionManager) -> str:
    """Return a non-sensitive readiness state after an explicit database ping."""
    if not manager.configured:
        return "unconfigured"
    try:
        await manager.ping()
    except (PyMongoError, RuntimeError):
        logger.exception("MongoDB readiness ping failed")
        return "unavailable"
    if not manager.indexes_ready:
        return "indexes_not_ready"
    return "connected"
