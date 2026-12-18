import asyncio
import os
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from pymongo import AsyncMongoClient

from app.e3_persistence.index_readiness import initialize_database_indexes
from app.e3_persistence.outbox import (
    deliver_calendar_events,
    enqueue_calendar_event,
    new_calendar_event_id,
)
from app.e4_communication.live_updates import CalendarPublishError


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
        pytest.skip("A local MongoDB replica set is required for outbox tests.")


class Publisher:
    def __init__(self, fail_count: int = 0) -> None:
        self.fail_count = fail_count
        self.events: list[tuple[str, str]] = []

    async def publish(self, court_id: str, event_id: str) -> None:
        self.events.append((court_id, event_id))
        if self.fail_count:
            self.fail_count -= 1
            raise CalendarPublishError("simulated delivery failure")


@pytest.mark.asyncio
async def test_outbox_commit_rollback_retry_and_duplicate_delivery() -> None:
    if urlsplit(MONGODB_URI).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Integration tests are restricted to local MongoDB hosts.")
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database_name = f"test_admin_outbox_{uuid4().hex}"
    database = client[database_name]
    try:
        await _prepare_local_replica_set(client)
        await initialize_database_indexes(database)

        rolled_back_event = new_calendar_event_id()
        async def rollback(session):
            await enqueue_calendar_event(database, "court-rollback", rolled_back_event, session)
            raise RuntimeError("force transaction rollback")

        with pytest.raises(RuntimeError, match="force transaction rollback"):
            async with client.start_session() as session:
                await session.with_transaction(rollback)
        assert await database["calendar_outbox"].count_documents(
            {"event_id": rolled_back_event}
        ) == 0

        committed_event = new_calendar_event_id()
        async def commit(session):
            await enqueue_calendar_event(database, "court-committed", committed_event, session)
            await enqueue_calendar_event(database, "court-committed", committed_event, session)

        async with client.start_session() as session:
            await session.with_transaction(commit)
        assert await database["calendar_outbox"].count_documents(
            {"event_id": committed_event}
        ) == 1

        publisher = Publisher(fail_count=1)
        assert await deliver_calendar_events(database, publisher) == 0
        event = await database["calendar_outbox"].find_one({"event_id": committed_event})
        assert event["status"] == "pending"
        await database["calendar_outbox"].update_one(
            {"event_id": committed_event},
            {"$set": {"available_at": event["created_at"]}},
        )
        assert await deliver_calendar_events(database, publisher) == 1
        assert publisher.events == [
            ("court-committed", committed_event),
            ("court-committed", committed_event),
        ]
        assert await deliver_calendar_events(database, publisher) == 0
        assert len(publisher.events) == 2
        delivered = await database["calendar_outbox"].find_one(
            {"event_id": committed_event}
        )
        assert delivered["status"] == "delivered"
    finally:
        await client.drop_database(database_name)
        await client.close()
