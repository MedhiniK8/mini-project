"""MongoDB persistence for administrator announcements."""

from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase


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


async def create_announcement(
    database: AsyncDatabase[dict[str, Any]],
    creator_id: ObjectId,
    content: str,
    start_at: datetime,
    end_at: datetime,
) -> dict[str, Any]:
    document = {
        "announcement_id": str(ObjectId()),
        "content": content,
        "start_at": start_at,
        "end_at": end_at,
        "created_by_user_id": creator_id,
        "status": "active",
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    await database["announcements"].insert_one(document)
    return document


async def list_announcements(database: AsyncDatabase[dict[str, Any]]) -> list[dict[str, Any]]:
    cursor = database["announcements"].find().sort("start_at", ASCENDING)
    return [document async for document in cursor]


async def list_active_announcements(database: AsyncDatabase[dict[str, Any]]) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    cursor = database["announcements"].find(
        {"status": {"$ne": "deleted"}, "start_at": {"$lte": now}, "end_at": {"$gt": now}}
    ).sort("start_at", ASCENDING)
    return [document async for document in cursor]


async def update_announcement(
    database: AsyncDatabase[dict[str, Any]],
    announcement_id: str,
    creator_id: ObjectId,
    content: str,
    start_at: datetime,
    end_at: datetime,
) -> dict[str, Any] | None:
    result = await database["announcements"].update_one(
        {
            "announcement_id": announcement_id,
            "created_by_user_id": creator_id,
            "status": {"$ne": "deleted"},
        },
        {
            "$set": {
                "content": content,
                "start_at": start_at,
                "end_at": end_at,
                "updated_at": datetime.now(timezone.utc),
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
