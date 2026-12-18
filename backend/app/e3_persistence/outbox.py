"""Durable calendar notifications stored alongside their business transactions."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.e4_communication.live_updates import CalendarBroadcaster, CalendarPublishError


_LEASE_SECONDS = 30
_MAX_RETRY_SECONDS = 300


async def enqueue_calendar_event(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    event_id: str,
    session: Any,
) -> None:
    now = datetime.now(timezone.utc)
    await database["calendar_outbox"].update_one(
        {"event_id": event_id},
        {
            "$setOnInsert": {
                "event_id": event_id,
                "court_id": court_id,
                "status": "pending",
                "attempts": 0,
                "created_at": now,
                "available_at": now,
            }
        },
        upsert=True,
        session=session,
    )


async def deliver_calendar_events(
    database: AsyncDatabase[dict[str, Any]],
    broadcaster: CalendarBroadcaster,
    *,
    limit: int = 100,
) -> int:
    """Claim and publish due outbox events; failures remain retryable."""
    delivered = 0
    for _ in range(limit):
        now = datetime.now(timezone.utc)
        event = await database["calendar_outbox"].find_one_and_update(
            {
                "$or": [
                    {"status": "pending", "available_at": {"$lte": now}},
                    {"status": "processing", "lease_until": {"$lte": now}},
                ]
            },
            {
                "$set": {
                    "status": "processing",
                    "lease_until": now + timedelta(seconds=_LEASE_SECONDS),
                },
                "$inc": {"attempts": 1},
            },
            sort=[("available_at", 1), ("created_at", 1)],
            return_document=ReturnDocument.AFTER,
        )
        if event is None:
            break
        try:
            await broadcaster.publish(event["court_id"], event["event_id"])
        except CalendarPublishError:
            attempts = int(event.get("attempts", 1))
            retry_seconds = min(2 ** min(attempts, 8), _MAX_RETRY_SECONDS)
            await database["calendar_outbox"].update_one(
                {"event_id": event["event_id"], "status": "processing"},
                {
                    "$set": {
                        "status": "pending",
                        "available_at": datetime.now(timezone.utc)
                        + timedelta(seconds=retry_seconds),
                        "last_error": "calendar_publish_failed",
                    },
                    "$unset": {"lease_until": ""},
                },
            )
            continue
        await database["calendar_outbox"].update_one(
            {"event_id": event["event_id"], "status": "processing"},
            {
                "$set": {
                    "status": "delivered",
                    "delivered_at": datetime.now(timezone.utc),
                },
                "$unset": {"lease_until": "", "last_error": ""},
            },
        )
        delivered += 1
    return delivered


def new_calendar_event_id() -> str:
    return str(uuid4())
