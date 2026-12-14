"""MongoDB-backed sport, court, and equipment catalog access."""

from typing import Any
from uuid import NAMESPACE_URL, uuid5

from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase


SPORTS = (
    ("Basketball", "Find a space for team play, practice, and friendly competition."),
    ("Badminton", "Explore a court for rallies, drills, and doubles games."),
    ("Table Tennis", "Book a table for quick matches and focused practice."),
    ("Squash", "Find an indoor court for fast-paced play and training."),
    ("Volleyball", "Explore a court for team practice and recreational games."),
    ("Kabaddi", "Find a space for team drills and competitive play."),
)


def sport_id_for(name: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"sports-booking:sport:{name.casefold()}"))


def court_id_for(sport_name: str, court_number: int) -> str:
    return str(
        uuid5(
            NAMESPACE_URL,
            f"sports-booking:court:{sport_id_for(sport_name)}:{court_number}",
        )
    )


def equipment_id_for(sport_name: str, name: str) -> str:
    return str(
        uuid5(
            NAMESPACE_URL,
            f"sports-booking:equipment:{sport_id_for(sport_name)}:{name.casefold()}",
        )
    )


async def ensure_catalog_indexes(database: AsyncDatabase[dict[str, Any]]) -> None:
    await database["sports"].create_index(
        [("sport_id", ASCENDING)], unique=True, name="uq_sports_id"
    )
    await database["courts"].create_index(
        [("court_id", ASCENDING)], unique=True, name="uq_courts_id"
    )
    await database["courts"].create_index(
        [("sport_id", ASCENDING), ("court_number", ASCENDING)],
        unique=True,
        name="uq_courts_sport_number",
    )
    await database["court_operating_hours"].create_index(
        [("court_id", ASCENDING), ("weekday", ASCENDING)],
        unique=True,
        name="uq_court_hours_weekday",
    )
    await database["equipment_items"].create_index(
        [("equipment_id", ASCENDING)], unique=True, name="uq_equipment_id"
    )
    await database["equipment_items"].create_index(
        [("sport_id", ASCENDING), ("name", ASCENDING)],
        unique=True,
        partialFilterExpression={"sport_id": {"$type": "string"}},
        name="uq_equipment_sport_name",
    )
    await database["admin_blocks"].create_index(
        [("court_id", ASCENDING), ("start", ASCENDING), ("end", ASCENDING)],
        name="ix_admin_blocks_court_interval",
    )


async def seed_required_sports(database: AsyncDatabase[dict[str, Any]]) -> None:
    collection = database["sports"]
    for name, description in SPORTS:
        existing = await collection.find_one(
            {"$or": [{"sport_id": sport_id_for(name)}, {"name": name}]},
            {"_id": 1},
        )
        if existing is not None:
            continue
        await collection.update_one(
            {"sport_id": sport_id_for(name)},
            {
                "$setOnInsert": {
                    "sport_id": sport_id_for(name),
                    "name": name,
                    "description": description,
                    "active": True,
                }
            },
            upsert=True,
        )


async def list_sports(database: AsyncDatabase[dict[str, Any]]) -> list[dict[str, Any]]:
    await ensure_catalog_indexes(database)
    await seed_required_sports(database)
    cursor = database["sports"].find({"active": True}).sort("name", ASCENDING)
    results = []
    async for document in cursor:
        minimum = document.get("min_players")
        maximum = document.get("max_players")
        results.append(
            {
                "sport_id": document["sport_id"],
                "name": document["name"],
                "description": document.get("description", ""),
                "configured": (
                    type(minimum) is int
                    and type(maximum) is int
                    and minimum > 0
                    and maximum >= minimum
                ),
                "min_players": minimum,
                "max_players": maximum,
            }
        )
    return results


async def list_courts(
    database: AsyncDatabase[dict[str, Any]],
    sport_id: str,
) -> list[dict[str, Any]]:
    await ensure_catalog_indexes(database)
    cursor = database["courts"].find(
        {"sport_id": sport_id, "active": True}
    ).sort("court_number", ASCENDING)
    courts = []
    async for document in cursor:
        hours_cursor = database["court_operating_hours"].find(
            {"court_id": document["court_id"]}
        ).sort("weekday", ASCENDING)
        hours = [
            {
                "weekday": item["weekday"],
                "opens_at": item["opens_at"],
                "closes_at": item["closes_at"],
            }
            async for item in hours_cursor
        ]
        capacity = document.get("capacity")
        courts.append(
            {
                "court_id": document["court_id"],
                "sport_id": document["sport_id"],
                "court_number": document["court_number"],
                "capacity": document.get("capacity"),
                "timezone": document.get("timezone"),
                "operating_hours": hours,
                "configured": (
                    type(capacity) is int
                    and capacity > 0
                    and bool(document.get("timezone"))
                    and bool(hours)
                ),
            }
        )
    return courts


async def get_sport(
    database: AsyncDatabase[dict[str, Any]],
    sport_id: str,
) -> dict[str, Any] | None:
    return await database["sports"].find_one({"sport_id": sport_id, "active": True})


async def get_court(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
) -> dict[str, Any] | None:
    return await database["courts"].find_one({"court_id": court_id, "active": True})


async def get_equipment(
    database: AsyncDatabase[dict[str, Any]],
    equipment_ids: list[str],
    sport_id: str,
) -> list[dict[str, Any]]:
    if not equipment_ids:
        return []
    cursor = database["equipment_items"].find(
        {
            "equipment_id": {"$in": equipment_ids},
            "sport_id": sport_id,
            "active": True,
        }
    )
    return [document async for document in cursor]


async def list_equipment(
    database: AsyncDatabase[dict[str, Any]],
    sport_id: str,
) -> list[dict[str, Any]]:
    await ensure_catalog_indexes(database)
    cursor = database["equipment_items"].find(
        {"active": True, "sport_id": sport_id}
    ).sort("name", ASCENDING)
    return [
        {
            "equipment_id": document["equipment_id"],
            "name": document["name"],
        }
        async for document in cursor
    ]
