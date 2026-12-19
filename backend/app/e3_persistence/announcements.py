"""MongoDB persistence for administrator announcements."""

from datetime import datetime, timedelta, timezone
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

ANNOUNCEMENT_RETENTION_DAYS = 7


def announcement_cutoff(now: datetime | None = None) -> datetime:
    return (now or datetime.now(timezone.utc)) - timedelta(days=ANNOUNCEMENT_RETENTION_DAYS)


def effective_announcement_published_at(document: dict[str, Any]) -> datetime:
    """Return the publication date for new and legacy announcement records."""
    published_at = document.get("published_at")
    if published_at is not None:
        created_at = document.get("created_at")
        if (
            created_at is not None
            and published_at == document.get("start_at")
            and created_at < published_at
        ):
            return created_at
        return published_at
    return document.get("created_at", document["start_at"])


def effective_announcement_title(document: dict[str, Any]) -> str:
    title = document.get("title")
    if isinstance(title, str) and title.strip():
        normalized = "".join(character for character in title.strip() if ord(character) >= 32 and ord(character) != 127)
        if normalized:
            return normalized[:180]
    first_line = str(document.get("content", "")).strip().splitlines()[0:1]
    if first_line:
        normalized = "".join(character for character in first_line[0] if ord(character) >= 32 and ord(character) != 127)
        return normalized[:120] or "CourtSide announcement"
    return "CourtSide announcement"


def _recent_announcement_query(
    now: datetime, *, status_filter: Any = None
) -> dict[str, Any]:
    cutoff = announcement_cutoff(now)
    return {
        "status": status_filter if status_filter is not None else "active",
        "end_at": {"$gt": now},
        "$or": [
            {"published_at": {"$gt": cutoff, "$lte": now}},
            {
                "published_at": {"$exists": False},
                "created_at": {"$gt": cutoff, "$lte": now},
            },
            {
                "published_at": {"$gt": now},
                "created_at": {"$gt": cutoff, "$lte": now},
            },
            {
                "published_at": {"$exists": False},
                "created_at": {"$exists": False},
                "start_at": {"$gt": cutoff, "$lte": now},
            },
        ],
    }


def _visible_through_event_query(now: datetime) -> dict[str, Any]:
    """Announcements are page-visible from publication until their event ends."""
    return {
        "status": "active",
        "end_at": {"$gt": now},
        "$or": [
            {"published_at": {"$lte": now}},
            {
                "published_at": {"$gt": now},
                "created_at": {"$lte": now},
            },
            {
                "published_at": {"$exists": False},
                "created_at": {"$lte": now},
            },
            {
                "published_at": {"$exists": False},
                "created_at": {"$exists": False},
                "start_at": {"$lte": now},
            },
        ],
    }


def announcement_expiry(document: dict[str, Any]) -> datetime:
    """Keep records for Home's seven-day feed and through the event end."""
    return max(
        effective_announcement_published_at(document) + timedelta(days=ANNOUNCEMENT_RETENTION_DAYS),
        document["end_at"],
    )


async def ensure_announcement_indexes(database: AsyncDatabase[dict[str, Any]]) -> None:
    await database["announcements"].create_index(
        [("announcement_id", ASCENDING)],
        unique=True,
        name="uq_announcements_id",
    )
    await database["announcements"].create_index(
        [("start_at", ASCENDING), ("end_at", ASCENDING)],
        name="ix_announcements_active_period",
    )
    await database["announcements"].create_index(
        [("created_by_user_id", ASCENDING)],
        name="ix_announcements_creator",
    )
    await database["announcements"].create_index(
        [("published_at", ASCENDING)],
        name="ix_announcements_published_at",
    )


async def create_announcement(
    database: AsyncDatabase[dict[str, Any]],
    creator_id: ObjectId,
    content: str,
    start_at: datetime,
    end_at: datetime,
    title: str | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    published_at = now or datetime.now(timezone.utc)
    document = {
        "announcement_id": str(ObjectId()),
        "title": (
            title.strip()
            if title and title.strip()
            else effective_announcement_title({"content": content})
        ),
        "content": content,
        "start_at": start_at,
        "end_at": end_at,
        "created_by_user_id": creator_id,
        "status": "active",
        "created_at": published_at,
        "updated_at": published_at,
        "published_at": published_at,
        "expires_at": max(
            published_at + timedelta(days=ANNOUNCEMENT_RETENTION_DAYS),
            end_at,
        ),
        # The durable campaign worker only processes announcements created by this flow.
        "email_notifications_pending": True,
    }
    await database["announcements"].insert_one(document)
    return document


async def list_announcements(database: AsyncDatabase[dict[str, Any]]) -> list[dict[str, Any]]:
    cursor = database["announcements"].find().sort("start_at", ASCENDING)
    return [document async for document in cursor]


async def list_active_announcements(database: AsyncDatabase[dict[str, Any]]) -> list[dict[str, Any]]:
    return await list_event_visible_announcements(database)


async def list_recent_announcements(
    database: AsyncDatabase[dict[str, Any]], *, now: datetime | None = None
) -> list[dict[str, Any]]:
    current = now or datetime.now(timezone.utc)
    cursor = database["announcements"].find(_recent_announcement_query(current))
    documents = [document async for document in cursor]
    cutoff = announcement_cutoff(current)
    return sorted(
        [
            item for item in documents
            if cutoff < effective_announcement_published_at(item) <= current
        ],
        key=effective_announcement_published_at,
        reverse=True,
    )


async def list_public_recent_announcements(
    database: AsyncDatabase[dict[str, Any]], *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """List only active, already-published announcements in the retention window."""
    current = now or datetime.now(timezone.utc)
    cursor = database["announcements"].find(
        _recent_announcement_query(current, status_filter="active")
    )
    documents = [document async for document in cursor]
    cutoff = announcement_cutoff(current)
    return sorted(
        [
            item for item in documents
            if cutoff < effective_announcement_published_at(item) <= current
        ],
        key=effective_announcement_published_at,
        reverse=True,
    )


async def list_event_visible_announcements(
    database: AsyncDatabase[dict[str, Any]], *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """List published announcements whose event has not ended yet."""
    current = now or datetime.now(timezone.utc)
    documents = [
        item async for item in database["announcements"].find(
            _visible_through_event_query(current)
        )
    ]
    published = [
        item for item in documents
        if effective_announcement_published_at(item) <= current
    ]
    return sorted(published, key=effective_announcement_published_at, reverse=True)


async def list_public_event_visible_announcements(
    database: AsyncDatabase[dict[str, Any]], *, now: datetime | None = None
) -> list[dict[str, Any]]:
    return await list_event_visible_announcements(database, now=now)


async def list_event_visible_announcements_for_account(
    database: AsyncDatabase[dict[str, Any]],
    *,
    account_type: str,
    account_id: str,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    announcements = await list_event_visible_announcements(database, now=now)
    if not announcements:
        return []
    ids = [item["announcement_id"] for item in announcements]
    receipts = await database["announcement_reads"].find(
        {"announcement_id": {"$in": ids}, "account_type": account_type, "account_id": account_id}
    ).to_list(length=len(ids))
    read_ids = {receipt["announcement_id"] for receipt in receipts}
    return [{**item, "is_read": item["announcement_id"] in read_ids} for item in announcements]


async def list_recent_announcements_for_account(
    database: AsyncDatabase[dict[str, Any]],
    *,
    account_type: str,
    account_id: str,
    unread_only: bool = False,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    announcements = await list_recent_announcements(database, now=now)
    if not announcements:
        return []
    ids = [item["announcement_id"] for item in announcements]
    receipts = await database["announcement_reads"].find(
        {
            "announcement_id": {"$in": ids},
            "account_type": account_type,
            "account_id": account_id,
        }
    ).to_list(length=len(ids))
    read_ids = {receipt["announcement_id"] for receipt in receipts}
    results = []
    for item in announcements:
        is_read = item["announcement_id"] in read_ids
        if unread_only and is_read:
            continue
        results.append({**item, "is_read": is_read})
    return results


async def mark_announcement_read(
    database: AsyncDatabase[dict[str, Any]],
    *,
    announcement_id: str,
    account_type: str,
    account_id: str,
    now: datetime | None = None,
) -> bool:
    current = now or datetime.now(timezone.utc)
    announcement = await database["announcements"].find_one(
        {
            **_visible_through_event_query(current),
            "announcement_id": announcement_id,
        }
    )
    if announcement is None or effective_announcement_published_at(announcement) > current:
        return False
    try:
        await database["announcement_reads"].update_one(
            {
                "announcement_id": announcement_id,
                "account_type": account_type,
                "account_id": account_id,
            },
            {
                "$setOnInsert": {
                    "announcement_id": announcement_id,
                    "account_type": account_type,
                    "account_id": account_id,
                    "read_at": current,
                    "expires_at": announcement.get(
                        "expires_at",
                        announcement_expiry(announcement),
                    ),
                }
            },
            upsert=True,
        )
    except DuplicateKeyError:
        # A concurrent mark-as-read already inserted the unique receipt.
        pass
    return True


async def mark_all_recent_announcements_read(
    database: AsyncDatabase[dict[str, Any]],
    *,
    account_type: str,
    account_id: str,
    now: datetime | None = None,
) -> int:
    announcements = await list_event_visible_announcements(database, now=now)
    marked = 0
    for item in announcements:
        await mark_announcement_read(
            database,
            announcement_id=item["announcement_id"],
            account_type=account_type,
            account_id=account_id,
            now=now,
        )
        marked += 1
    return marked


async def cleanup_expired_announcements(
    database: AsyncDatabase[dict[str, Any]], *, now: datetime | None = None
) -> int:
    """Remove expired announcements, including legacy documents without TTL fields."""
    current = now or datetime.now(timezone.utc)
    result = await database["announcements"].delete_many(
        {
            "$and": [
                {
                    "$or": [
                        {"expires_at": {"$lte": current}},
                        {
                            "expires_at": {"$exists": False},
                            "published_at": {"$lte": announcement_cutoff(current)},
                        },
                        {
                            "expires_at": {"$exists": False},
                            "published_at": {"$exists": False},
                            "created_at": {"$lte": announcement_cutoff(current)},
                        },
                        {
                            "expires_at": {"$exists": False},
                            "published_at": {"$exists": False},
                            "created_at": {"$exists": False},
                            "start_at": {"$lte": announcement_cutoff(current)},
                        },
                    ]
                },
                {"$or": [{"end_at": {"$lte": current}}, {"end_at": {"$exists": False}}]},
            ]
        }
    )
    await database["announcement_reads"].delete_many(
        {"expires_at": {"$lte": current}}
    )
    return result.deleted_count


async def extend_announcement_expiry_through_event(
    database: AsyncDatabase[dict[str, Any]],
) -> None:
    """Backfill announcement and read-receipt TTL dates for ongoing events."""
    effective_published = {
        "$ifNull": [
            "$published_at",
            {"$ifNull": ["$created_at", "$start_at"]},
        ]
    }
    home_expiry = {"$add": [effective_published, ANNOUNCEMENT_RETENTION_DAYS * 24 * 60 * 60 * 1000]}
    await database["announcements"].update_many(
        {"status": {"$ne": "deleted"}, "end_at": {"$exists": True}},
        [{"$set": {"expires_at": {"$max": ["$end_at", home_expiry, {"$ifNull": ["$expires_at", home_expiry]}]}}}],
    )
    now = datetime.now(timezone.utc)
    ongoing = database["announcements"].find(
        {"status": "active", "end_at": {"$gt": now}}
    )
    async for announcement in ongoing:
        await database["announcement_reads"].update_many(
            {"announcement_id": announcement["announcement_id"]},
            {"$max": {"expires_at": announcement_expiry(announcement)}},
        )


async def update_announcement(
    database: AsyncDatabase[dict[str, Any]],
    announcement_id: str,
    creator_id: ObjectId,
    content: str,
    start_at: datetime,
    end_at: datetime,
    title: str | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    existing = await database["announcements"].find_one(
        {
            "announcement_id": announcement_id,
            "created_by_user_id": creator_id,
            "status": {"$ne": "deleted"},
        }
    )
    if existing is None:
        return None
    updated_at = now or datetime.now(timezone.utc)
    published_at = effective_announcement_published_at(existing)
    expires_at = max(published_at + timedelta(days=ANNOUNCEMENT_RETENTION_DAYS), end_at)
    result = await database["announcements"].update_one(
        {
            "announcement_id": announcement_id,
            "created_by_user_id": creator_id,
            "status": {"$ne": "deleted"},
        },
        {
            "$set": {
                "content": content,
                "title": (
                    title.strip()
                    if title and title.strip()
                    else existing.get("title") or effective_announcement_title({"content": content})
                ),
                "start_at": start_at,
                "end_at": end_at,
                "updated_at": updated_at,
                "published_at": published_at,
                "expires_at": expires_at,
            }
        },
    )
    if result.matched_count != 1:
        return None
    return await database["announcements"].find_one(
        {
            "announcement_id": announcement_id,
            "created_by_user_id": creator_id,
            "status": {"$ne": "deleted"},
        }
    )


async def delete_announcement(
    database: AsyncDatabase[dict[str, Any]],
    announcement_id: str,
    creator_id: ObjectId,
) -> dict[str, Any] | None:
    result = await database["announcements"].find_one(
        {"announcement_id": announcement_id, "created_by_user_id": creator_id}
    )
    if result is None:
        return None
    await database["announcements"].update_one(
        {"announcement_id": announcement_id, "created_by_user_id": creator_id},
        {
            "$set": {
                "status": "deleted",
                "deleted_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )
    result["status"] = "deleted"
    return result
