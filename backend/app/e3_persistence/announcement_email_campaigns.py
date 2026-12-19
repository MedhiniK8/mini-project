"""Durable, resumable recipient fan-out for published announcements."""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from pymongo import ASCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.e3_persistence.announcements import effective_announcement_published_at, effective_announcement_title
from app.e3_persistence.email_outbox import enqueue_email
from app.e4_communication.email_service import is_valid_email_address
from app.e4_communication.email_templates import announcement_notification_email

CAMPAIGN_BATCH_SIZE = 100
CAMPAIGN_LEASE_SECONDS = 120


async def materialize_due_announcement_campaigns(
    database: AsyncDatabase[dict[str, Any]],
    settings: Settings,
    *,
    now: datetime | None = None,
    limit: int = 20,
) -> int:
    """Create durable campaigns for new immediate or scheduled publications."""
    current = now or datetime.now(timezone.utc)
    cursor = database["announcements"].find(
        {
            "status": "active",
            "email_notifications_pending": True,
            "published_at": {"$lte": current},
        }
    ).sort("published_at", ASCENDING).limit(limit)
    announcements = await cursor.to_list(length=limit)
    created = 0
    for announcement in announcements:
        published_at = effective_announcement_published_at(announcement)
        campaign = {
            "announcement_id": announcement["announcement_id"],
            "title": effective_announcement_title(announcement),
            "content": announcement["content"],
            "published_at": published_at,
            "announcement_url": (
                f"{settings.frontend_origin.rstrip('/')}/announcements"
                f"?selected={announcement['announcement_id']}"
            ),
            "account_type": "student",
            "cursor_id": None,
            "status": "pending",
            "attempts": 0,
            "available_at": current,
            "created_at": current,
        }
        try:
            result = await database["announcement_email_campaigns"].update_one(
                {"announcement_id": campaign["announcement_id"]},
                {"$setOnInsert": campaign},
                upsert=True,
            )
            if result.upserted_id is not None:
                created += 1
        except DuplicateKeyError:
            # Another instance inserted the unique campaign concurrently.
            pass
        await database["announcements"].update_one(
            {
                "announcement_id": announcement["announcement_id"],
                "email_notifications_pending": True,
            },
            {"$set": {"email_notifications_pending": False, "email_notifications_queued_at": current}},
        )
    return created


async def claim_announcement_email_campaign(
    database: AsyncDatabase[dict[str, Any]], *, now: datetime | None = None
) -> dict[str, Any] | None:
    current = now or datetime.now(timezone.utc)
    return await database["announcement_email_campaigns"].find_one_and_update(
        {
            "$or": [
                {"status": "pending", "available_at": {"$lte": current}},
                {"status": "processing", "lease_until": {"$lte": current}},
            ]
        },
        {
            "$set": {
                "status": "processing",
                "lease_token": secrets.token_urlsafe(24),
                "lease_until": current + timedelta(seconds=CAMPAIGN_LEASE_SECONDS),
            },
            "$inc": {"attempts": 1},
        },
        sort=[("available_at", ASCENDING), ("created_at", ASCENDING)],
        return_document=ReturnDocument.AFTER,
    )


async def _save_campaign_progress(
    database: AsyncDatabase[dict[str, Any]], campaign: dict[str, Any], updates: dict[str, Any]
) -> bool:
    result = await database["announcement_email_campaigns"].update_one(
        {
            "announcement_id": campaign["announcement_id"],
            "status": "processing",
            "lease_token": campaign["lease_token"],
        },
        {
            "$set": updates,
            "$unset": {"lease_token": "", "lease_until": ""},
        },
    )
    return result.modified_count == 1


def _recipient_query(published_at: datetime, cursor_id: Any) -> dict[str, Any]:
    query: dict[str, Any] = {
        "deleted": {"$ne": True},
        "$or": [
            {"created_at": {"$lte": published_at}},
            {"created_at": {"$exists": False}},
        ],
    }
    if cursor_id is not None:
        query["_id"] = {"$gt": cursor_id}
    return query


async def process_one_announcement_email_campaign(
    database: AsyncDatabase[dict[str, Any]],
    settings: Settings,
    *,
    now: datetime | None = None,
    batch_size: int = CAMPAIGN_BATCH_SIZE,
) -> bool:
    """Queue one recipient batch; each outbox event has a stable unique key."""
    current = now or datetime.now(timezone.utc)
    campaign = await claim_announcement_email_campaign(database, now=current)
    if campaign is None:
        return False

    account_type = campaign["account_type"]
    collection_name = "users" if account_type == "student" else "admins"
    cursor = database[collection_name].find(
        _recipient_query(campaign["published_at"], campaign.get("cursor_id"))
    ).sort("_id", ASCENDING).limit(batch_size)
    accounts = await cursor.to_list(length=batch_size)

    if not accounts:
        if account_type == "student":
            await _save_campaign_progress(
                database,
                campaign,
                {"status": "pending", "account_type": "admin", "cursor_id": None, "available_at": current},
            )
        else:
            await _save_campaign_progress(
                database,
                campaign,
                {"status": "completed", "completed_at": current},
            )
        return True

    published = campaign["published_at"].astimezone(ZoneInfo("Asia/Kolkata"))
    date_label = published.strftime("%d %b %Y, %I:%M %p IST")
    content = announcement_notification_email(
        campaign["title"],
        campaign["content"],
        date_label,
        campaign["announcement_url"],
    )
    for account in accounts:
        raw_email = account.get("email")
        if not is_valid_email_address(raw_email):
            continue
        recipient = raw_email.strip().lower()
        await enqueue_email(
            database,
            event_key=(
                f"announcement:{campaign['announcement_id']}:{account_type}:{account['_id']}"
            ),
            recipient=recipient,
            category="announcement_notification",
            content=content,
            settings=settings,
        )

    # Reprocessing after a crash is harmless: email_outbox's unique event_key
    # makes the already-queued part of this batch a no-op.
    progress = {
        "status": "pending",
        "cursor_id": accounts[-1]["_id"],
        "available_at": current,
        "queued_through_id": accounts[-1]["_id"],
    }
    await _save_campaign_progress(database, campaign, progress)
    return True


async def process_announcement_email_batch(
    database: AsyncDatabase[dict[str, Any]], settings: Settings
) -> int:
    """Discover due publications and queue a bounded number of recipient batches."""
    await materialize_due_announcement_campaigns(database, settings)
    processed = 0
    for _ in range(4):
        if not await process_one_announcement_email_campaign(database, settings):
            break
        processed += 1
    return processed
