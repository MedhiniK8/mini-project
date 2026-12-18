import os
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from app.e3_persistence.facility import (
    add_court_with_operating_hours,
    set_court_active,
)
from app.e3_persistence.index_readiness import initialize_database_indexes


MONGODB_URI = os.getenv("TEST_MONGODB_URI")
pytestmark = pytest.mark.skipif(
    not MONGODB_URI,
    reason="Set TEST_MONGODB_URI to a disposable local replica-set MongoDB URI.",
)


async def _prepare_local_replica_set(client: AsyncMongoClient) -> None:
    if urlsplit(MONGODB_URI).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Integration tests are restricted to local MongoDB hosts.")
    hello = await client.admin.command("hello")
    if not hello.get("setName"):
        pytest.skip("A local MongoDB replica set is required for court creation tests.")


async def _seed_sport(database) -> str:
    sport_id = str(uuid4())
    await database["sports"].insert_one(
        {
            "sport_id": sport_id,
            "name": "Basketball",
            "active": True,
            "min_players": 1,
            "configuration_revision": 0,
        }
    )
    return sport_id


def _hours():
    return [
        {"weekday": 0, "opens_at": "08:00", "closes_at": "20:00"},
        {"weekday": 1, "opens_at": "08:00", "closes_at": "20:00"},
    ]


@pytest.mark.asyncio
async def test_court_and_operating_hours_commit_atomically_and_respect_initial_status() -> None:
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database_name = f"test_admin_courts_{uuid4().hex}"
    database = client[database_name]
    try:
        await _prepare_local_replica_set(client)
        await initialize_database_indexes(database)
        sport_id = await _seed_sport(database)

        active_id = str(uuid4())
        active_court = await add_court_with_operating_hours(
            database,
            active_id,
            sport_id,
            "A1",
            "North Court",
            12,
            "Asia/Kolkata",
            _hours(),
            True,
        )
        assert active_court["active"] is True
        assert await database["court_operating_hours"].count_documents(
            {"court_id": active_id}
        ) == 2

        inactive_id = str(uuid4())
        inactive_court = await add_court_with_operating_hours(
            database,
            inactive_id,
            sport_id,
            "A2",
            "South Court",
            12,
            "Asia/Kolkata",
            _hours(),
            False,
        )
        assert inactive_court["active"] is False
        await set_court_active(database, inactive_id, True)
        activated = await database["courts"].find_one({"court_id": inactive_id})
        assert activated["active"] is True
    finally:
        await client.drop_database(database_name)
        await client.close()


@pytest.mark.asyncio
async def test_failed_operating_hours_insert_rolls_back_court_creation() -> None:
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database_name = f"test_admin_court_rollback_{uuid4().hex}"
    database = client[database_name]
    try:
        await _prepare_local_replica_set(client)
        await initialize_database_indexes(database)
        sport_id = await _seed_sport(database)
        await database["court_operating_hours"].create_index(
            [("court_id", 1)],
            unique=True,
            name="test_one_hours_record_per_court",
        )

        court_id = str(uuid4())
        with pytest.raises(PyMongoError):
            await add_court_with_operating_hours(
                database,
                court_id,
                sport_id,
                "A1",
                "Court with invalid persisted hours",
                12,
                "Asia/Kolkata",
                _hours(),
                True,
            )

        assert await database["courts"].count_documents({"court_id": court_id}) == 0
        assert await database["court_operating_hours"].count_documents(
            {"court_id": court_id}
        ) == 0
    finally:
        await client.drop_database(database_name)
        await client.close()
