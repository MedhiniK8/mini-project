"""Idempotently insert approved initial sports, courts, and equipment."""

import argparse
import asyncio
from typing import Any

from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings
from app.e3_persistence.catalog import (
    SPORTS,
    court_id_for,
    ensure_catalog_indexes,
    equipment_id_for,
    seed_required_sports,
    sport_id_for,
)


INITIAL_COURT_COUNTS = {
    "Basketball": 1,
    "Badminton": 2,
    "Table Tennis": 5,
    "Squash": 2,
    "Volleyball": 1,
    "Kabaddi": 1,
}
INITIAL_EQUIPMENT = {
    "Basketball": ("Basketball", 9),
    "Badminton": ("Badminton Equipment Set", 2),
    "Table Tennis": ("Table Tennis Equipment Set", 3),
    "Squash": ("Squash Equipment Set", 2),
    "Volleyball": ("Volleyball", 1),
}


async def initialize_initial_facility(
    database: AsyncDatabase[dict[str, Any]],
) -> dict[str, int]:
    """Insert only missing initial records; existing records are never replaced."""
    await ensure_catalog_indexes(database)
    await seed_required_sports(database)

    sport_ids: dict[str, str] = {}
    for name, _ in SPORTS:
        sport = await database["sports"].find_one(
            {"name": name},
            {"_id": 0, "sport_id": 1},
        )
        sport_ids[name] = (
            sport["sport_id"] if sport is not None else sport_id_for(name)
        )

    inserted_courts = 0
    inserted_equipment = 0
    for name, _ in SPORTS:
        sport_id = sport_ids[name]
        for court_number in range(1, INITIAL_COURT_COUNTS[name] + 1):
            result = await database["courts"].update_one(
                {"sport_id": sport_id, "court_number": court_number},
                {
                    "$setOnInsert": {
                        "court_id": court_id_for(name, court_number),
                        "sport_id": sport_id,
                        "court_number": court_number,
                        "active": True,
                        "configuration_revision": 0,
                    }
                },
                upsert=True,
            )
            inserted_courts += int(result.upserted_id is not None)

        equipment = INITIAL_EQUIPMENT.get(name)
        if equipment is None:
            continue
        equipment_name, stock = equipment
        result = await database["equipment_items"].update_one(
            {"sport_id": sport_id, "name": equipment_name},
            {
                "$setOnInsert": {
                    "equipment_id": equipment_id_for(name, equipment_name),
                    "sport_id": sport_id,
                    "name": equipment_name,
                    "stock": stock,
                    "active": True,
                    "allocation_revision": 0,
                }
            },
            upsert=True,
        )
        inserted_equipment += int(result.upserted_id is not None)
    return {
        "sports_initialized": len(SPORTS),
        "courts_inserted": inserted_courts,
        "equipment_inserted": inserted_equipment,
    }


async def _apply(settings: Settings) -> dict[str, int]:
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is not configured.")
    client = AsyncMongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=settings.mongodb_connect_timeout_ms,
        tz_aware=True,
    )
    try:
        await client.admin.command("ping")
        return await initialize_initial_facility(client[settings.mongodb_database])
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Insert only missing approved initial facility records."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Connect and initialize MongoDB (otherwise display a no-write preview).",
    )
    parser.add_argument(
        "--confirm-database",
        help="Must exactly match MONGODB_DATABASE when --apply is used.",
    )
    arguments = parser.parse_args()
    settings = Settings()

    if not arguments.apply:
        print(
            "No database writes made. Approved initial data: "
            f"{sum(INITIAL_COURT_COUNTS.values())} courts and "
            f"{len(INITIAL_EQUIPMENT)} equipment types."
        )
        return
    if arguments.confirm_database != settings.mongodb_database:
        raise SystemExit(
            "--confirm-database must exactly match the configured database name."
        )
    inserted = asyncio.run(_apply(settings))
    print(
        f"Initialized {inserted['sports_initialized']} sports; inserted "
        f"{inserted['courts_inserted']} courts and "
        f"{inserted['equipment_inserted']} equipment types into "
        f"{settings.mongodb_database!r}. Existing records were preserved."
    )


if __name__ == "__main__":
    main()
