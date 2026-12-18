import asyncio
import os
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pymongo import AsyncMongoClient, MongoClient

from app.config import Settings
from app.e3_persistence.index_readiness import (
    IndexReadinessError,
    REQUIRED_INDEXES,
    initialize_database_indexes,
)
from app.e3_persistence.mongo import MongoConnectionManager
from app.main import create_app


MONGODB_URI = os.getenv("TEST_MONGODB_URI")
pytestmark = pytest.mark.skipif(
    not MONGODB_URI,
    reason="Set TEST_MONGODB_URI to a disposable local replica-set MongoDB URI.",
)


def _require_local_replica_set(uri: str) -> None:
    if urlsplit(uri).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Integration tests are restricted to local MongoDB hosts.")
    with MongoClient(uri, serverSelectionTimeoutMS=3000) as client:
        hello = client.admin.command("hello")
    if not hello.get("setName"):
        pytest.skip("A local MongoDB replica set is required for transaction readiness tests.")


def test_index_initialization_verifies_actual_definitions_and_is_idempotent() -> None:
    database_name = f"test_index_readiness_{uuid4().hex}"
    _require_local_replica_set(MONGODB_URI)

    async def verify() -> None:
        client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
        database = client[database_name]
        try:
            await initialize_database_indexes(database)
            await initialize_database_indexes(database)
            for spec in REQUIRED_INDEXES:
                indexes_cursor = await database[spec.collection].list_indexes()
                indexes = [item async for item in indexes_cursor]
                actual = next(item for item in indexes if item["name"] == spec.name)
                assert tuple(actual["key"].items()) == spec.keys
                assert actual.get("unique", False) is spec.unique
                assert actual.get("sparse", False) is spec.sparse
                assert actual.get("expireAfterSeconds") == spec.expire_after_seconds
                assert actual.get("partialFilterExpression") == spec.partial_filter
                assert actual.get("collation") == spec.collation
                assert actual.get("hidden", False) is spec.hidden
        finally:
            await client.drop_database(database_name)
            await client.close()

    asyncio.run(verify())


def test_conflicting_index_definition_fails_closed_without_replacement() -> None:
    database_name = f"test_index_conflict_{uuid4().hex}"
    _require_local_replica_set(MONGODB_URI)

    async def verify_conflict() -> None:
        client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
        database = client[database_name]
        try:
            await database["users"].create_index(
                [("email", 1), ("usn", 1)], unique=True, name="uq_users_email"
            )
            with pytest.raises(IndexReadinessError):
                await initialize_database_indexes(database)
            indexes_cursor = await database["users"].list_indexes()
            indexes = [item async for item in indexes_cursor]
            conflicting = next(item for item in indexes if item["name"] == "uq_users_email")
            assert tuple(conflicting["key"].items()) == (("email", 1), ("usn", 1))
        finally:
            await client.drop_database(database_name)
            await client.close()

    asyncio.run(verify_conflict())


def test_application_startup_establishes_index_readiness() -> None:
    database_name = f"test_startup_readiness_{uuid4().hex}"
    settings = Settings(
        _env_file=None,
        mongodb_uri=MONGODB_URI,
        mongodb_database=database_name,
        frontend_origin="http://localhost:5173",
    )
    manager = MongoConnectionManager(settings)
    try:
        _require_local_replica_set(MONGODB_URI)
        with TestClient(create_app(settings, manager)):
            assert manager.indexes_ready is True
        assert manager.indexes_ready is False
    finally:
        with MongoClient(MONGODB_URI) as client:
            client.drop_database(database_name)
