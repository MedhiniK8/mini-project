import asyncio
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from pymongo import AsyncMongoClient

from app.config import Settings
from app.e3_persistence.email_outbox import (
    claim_email,
    content_from_event,
    enqueue_email,
)
from app.e3_persistence.index_readiness import initialize_database_indexes
from app.e4_communication.email_service import EmailContent

MONGODB_URI = os.getenv("TEST_MONGODB_URI")
pytestmark = pytest.mark.skipif(
    not MONGODB_URI,
    reason="Set TEST_MONGODB_URI to a disposable local replica-set MongoDB URI.",
)


@pytest.mark.asyncio
async def test_email_outbox_commit_deduplication_and_atomic_lease_claim() -> None:
    if urlsplit(MONGODB_URI).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Integration tests are restricted to local MongoDB hosts.")
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database_name = f"test_email_outbox_{uuid4().hex}"
    database = client[database_name]
    settings = Settings(
        _env_file=None,
        email_payload_encryption_key=Fernet.generate_key().decode("ascii"),
    )
    event_key = f"test:{uuid4()}"
    content = EmailContent("Private test", "Code 004215", "<p>Code 004215</p>")
    try:
        await initialize_database_indexes(database)

        async def add_event(session):
            assert await enqueue_email(
                database,
                event_key=event_key,
                recipient="test@example.com",
                category="test",
                content=content,
                settings=settings,
                session=session,
            )

        async with client.start_session() as session:
            await session.with_transaction(add_event)

        rollback_key = f"test:rollback:{uuid4()}"

        async def add_then_rollback(session):
            await enqueue_email(
                database,
                event_key=rollback_key,
                recipient="test@example.com",
                category="test",
                content=content,
                settings=settings,
                session=session,
            )
            raise RuntimeError("force email outbox rollback")

        with pytest.raises(RuntimeError, match="force email outbox rollback"):
            async with client.start_session() as session:
                await session.with_transaction(add_then_rollback)
        assert await database["email_outbox"].count_documents(
            {"event_key": rollback_key}
        ) == 0

        assert not await enqueue_email(
            database,
            event_key=event_key,
            recipient="test@example.com",
            category="test",
            content=content,
            settings=settings,
        )
        stored = await database["email_outbox"].find_one({"event_key": event_key})
        assert stored["payload_encrypted"] is True
        assert "payload" not in stored
        assert "004215" not in stored["encrypted_payload"]
        assert content_from_event(settings, stored) == content

        claims = await asyncio.gather(claim_email(database), claim_email(database))
        claimed = [event for event in claims if event is not None]
        assert len(claimed) == 1
        assert await claim_email(database) is None
        await database["email_outbox"].update_one(
            {"event_key": event_key},
            {"$set": {"lease_until": datetime.now(timezone.utc) - timedelta(seconds=1)}},
        )
        recovered = await claim_email(database)
        assert recovered is not None
        assert recovered["lease_token"] != claimed[0]["lease_token"]
    finally:
        await client.drop_database(database_name)
        await client.close()
