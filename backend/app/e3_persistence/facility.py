"""Persistence operations for future authenticated facility administration."""

from collections.abc import Sequence
from datetime import datetime, time, timezone
from typing import Any, TypedDict
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo
from bson import ObjectId

from pymongo.asynchronous.database import AsyncDatabase

from app.contracts.booking import TimeInterval
from app.e3_persistence.outbox import enqueue_calendar_event, new_calendar_event_id


class FacilityConfigurationConflict(ValueError):
    """Raised when a requested change would invalidate an active reservation."""


class FacilityRecordNotFound(ValueError):
    """Raised when an administrative operation targets a missing record."""


class OperatingHour(TypedDict):
    weekday: int
    opens_at: str
    closes_at: str


def _normalize_operating_hours(
    weekly_hours: Sequence[OperatingHour],
    *,
    require_nonempty: bool = True,
) -> dict[int, tuple[time, time]]:
    hours_by_weekday: dict[int, tuple[time, time]] = {}
    for entry in weekly_hours:
        weekday = entry["weekday"]
        opens_at = time.fromisoformat(entry["opens_at"])
        closes_at = time.fromisoformat(entry["closes_at"])
        if (
            type(weekday) is not int
            or not 0 <= weekday <= 6
            or weekday in hours_by_weekday
            or opens_at.tzinfo is not None
            or closes_at.tzinfo is not None
            or opens_at.second
            or opens_at.microsecond
            or closes_at.second
            or closes_at.microsecond
            or opens_at >= closes_at
        ):
            raise ValueError("Each weekday must have one valid, same-day HH:MM interval.")
        hours_by_weekday[weekday] = (opens_at, closes_at)
    if require_nonempty and not hours_by_weekday:
        raise ValueError("At least one operating day must be configured.")
    return hours_by_weekday


async def _bump_revision(
    database: AsyncDatabase[dict[str, Any]],
    collection_name: str,
    key_name: str,
    key_value: str,
    revision_name: str,
    session: Any,
) -> None:
    result = await database[collection_name].update_one(
        {key_name: key_value},
        {"$inc": {revision_name: 1}},
        session=session,
    )
    if result.matched_count != 1:
        raise FacilityRecordNotFound(f"{collection_name} record was not found.")


async def add_court(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    sport_id: str,
    court_number: str | int,
    capacity: int,
    timezone_name: str,
) -> dict[str, Any]:
    if (
        type(capacity) is not int
        or capacity <= 0
        or isinstance(court_number, bool)
        or not str(court_number).strip()
    ):
        raise ValueError("Court number and capacity must be valid.")
    court_id = str(UUID(court_id))
    sport_id = str(UUID(sport_id))
    ZoneInfo(timezone_name)
    sport = await database["sports"].find_one(
        {"sport_id": sport_id, "active": True}
    )
    if sport is None:
        raise FacilityRecordNotFound("Active sport was not found.")
    if (
        isinstance(sport.get("min_players"), int)
        and capacity < sport["min_players"]
    ):
        raise ValueError("Court capacity cannot be below the sport's minimum players.")
    document = {
        "court_id": court_id,
        "sport_id": sport_id,
        "court_number": court_number,
        "capacity": capacity,
        "timezone": timezone_name,
        "active": False,
        "configuration_revision": 0,
    }
    await database["courts"].insert_one(document)
    return document


async def add_court_with_operating_hours(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    sport_id: str,
    court_number: str | int,
    court_name: str,
    capacity: int,
    timezone_name: str,
    weekly_hours: Sequence[OperatingHour],
    active: bool,
) -> dict[str, Any]:
    if (
        type(capacity) is not int
        or capacity <= 0
        or isinstance(court_number, bool)
        or not str(court_number).strip()
        or not court_name.strip()
        or type(active) is not bool
    ):
        raise ValueError("Court identity, capacity, and active state must be valid.")
    court_id = str(UUID(court_id))
    sport_id = str(UUID(sport_id))
    ZoneInfo(timezone_name)
    hours_by_weekday = _normalize_operating_hours(weekly_hours)

    async def transaction_body(session: Any) -> dict[str, Any]:
        await _bump_revision(
            database,
            "sports",
            "sport_id",
            sport_id,
            "configuration_revision",
            session,
        )
        sport = await database["sports"].find_one(
            {"sport_id": sport_id, "active": True},
            {"min_players": 1},
            session=session,
        )
        if sport is None:
            raise FacilityRecordNotFound("Active sport was not found.")
        if (
            isinstance(sport.get("min_players"), int)
            and capacity < sport["min_players"]
        ):
            raise ValueError("Court capacity cannot be below the sport's minimum players.")

        court = {
            "court_id": court_id,
            "sport_id": sport_id,
            "court_number": court_number,
            "court_name": court_name.strip(),
            "capacity": capacity,
            "timezone": timezone_name,
            "active": active,
            "configuration_revision": 0,
        }
        await database["courts"].insert_one(court, session=session)
        await database["court_operating_hours"].insert_many(
            [
                {
                    "court_id": court_id,
                    "weekday": weekday,
                    "opens_at": opens_at.isoformat(timespec="minutes"),
                    "closes_at": closes_at.isoformat(timespec="minutes"),
                }
                for weekday, (opens_at, closes_at) in sorted(hours_by_weekday.items())
            ],
            ordered=True,
            session=session,
        )
        return court

    async with database.client.start_session() as session:
        return await session.with_transaction(transaction_body)


async def set_court_active(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    active: bool,
) -> None:
    async def transaction_body(session: Any) -> None:
        await _bump_revision(
            database, "courts", "court_id", court_id, "configuration_revision", session
        )
        if active:
            court = await database["courts"].find_one(
                {"court_id": court_id},
                {"timezone": 1},
                session=session,
            )
            if court is None:
                raise FacilityRecordNotFound("Court record was not found.")
            if not court.get("timezone"):
                raise FacilityConfigurationConflict(
                    "A court requires a timezone before it can be activated."
                )
            try:
                ZoneInfo(court["timezone"])
            except (KeyError, TypeError, ValueError) as error:
                raise FacilityConfigurationConflict(
                    "A court requires a valid timezone before it can be activated."
                ) from error
            hours_cursor = database["court_operating_hours"].find(
                {"court_id": court_id},
                session=session,
            )
            hours = await hours_cursor.to_list(length=7)
            try:
                _normalize_operating_hours(
                    [
                        {
                            "weekday": item["weekday"],
                            "opens_at": item["opens_at"],
                            "closes_at": item["closes_at"],
                        }
                        for item in hours
                    ]
                )
            except (KeyError, TypeError, ValueError) as error:
                raise FacilityConfigurationConflict(
                    "A court requires valid operating hours before it can be activated."
                ) from error
        if not active:
            booking = await database["bookings"].find_one(
                {
                    "court_id": court_id,
                    "status": "confirmed",
                    "end": {"$gt": datetime.now(timezone.utc)},
                },
                {"_id": 1},
                session=session,
            )
            if booking is not None:
                raise FacilityConfigurationConflict(
                    "Court cannot be disabled while it has a current or future booking."
                )
        await database["courts"].update_one(
            {"court_id": court_id},
            {"$set": {"active": active}},
            session=session,
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)


async def set_court_capacity(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    capacity: int,
) -> None:
    if type(capacity) is not int or capacity <= 0:
        raise ValueError("Court capacity must be positive.")

    async def transaction_body(session: Any) -> None:
        await _bump_revision(
            database, "courts", "court_id", court_id, "configuration_revision", session
        )
        court = await database["courts"].find_one(
            {"court_id": court_id}, {"sport_id": 1}, session=session
        )
        if court is None:
            raise FacilityRecordNotFound("Court record was not found.")
        sport = await database["sports"].find_one(
            {"sport_id": court["sport_id"]}, {"min_players": 1}, session=session
        )
        if (
            sport is not None
            and isinstance(sport.get("min_players"), int)
            and capacity < sport["min_players"]
        ):
            raise FacilityConfigurationConflict(
                "Court capacity cannot be below the sport's minimum players."
            )
        booking = await database["bookings"].find_one(
            {
                "court_id": court_id,
                "status": "confirmed",
                "end": {"$gt": datetime.now(timezone.utc)},
                "player_count": {"$gt": capacity},
            },
            {"_id": 1},
            session=session,
        )
        if booking is not None:
            raise FacilityConfigurationConflict(
                "Capacity cannot be reduced below players in a current or future booking."
            )
        await database["courts"].update_one(
            {"court_id": court_id},
            {"$set": {"capacity": capacity}},
            session=session,
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)


async def set_court_timezone(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    timezone_name: str,
) -> None:
    zone = ZoneInfo(timezone_name)

    async def transaction_body(session: Any) -> None:
        await _bump_revision(
            database, "courts", "court_id", court_id, "configuration_revision", session
        )
        court = await database["courts"].find_one(
            {"court_id": court_id}, {"timezone": 1}, session=session
        )
        if court is None:
            raise FacilityRecordNotFound("Court record was not found.")
        if court.get("timezone") == timezone_name:
            return
        booking = await database["bookings"].find_one(
            {
                "court_id": court_id,
                "status": "confirmed",
                "end": {"$gt": datetime.now(timezone.utc)},
            },
            {"_id": 1},
            session=session,
        )
        if booking is not None:
            raise FacilityConfigurationConflict(
                "Timezone cannot change while the court has a current or future booking."
            )
        await database["courts"].update_one(
            {"court_id": court_id},
            {"$set": {"timezone": zone.key}},
            session=session,
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)


async def set_sport_player_limits(
    database: AsyncDatabase[dict[str, Any]],
    sport_id: str,
    min_players: int,
    max_players: int,
) -> None:
    if (
        type(min_players) is not int
        or type(max_players) is not int
        or min_players <= 0
        or max_players < min_players
    ):
        raise ValueError("Player limits must be positive and maximum must be at least minimum.")

    async def transaction_body(session: Any) -> None:
        await _bump_revision(
            database, "sports", "sport_id", sport_id, "configuration_revision", session
        )
        undersized_court = await database["courts"].find_one(
            {
                "sport_id": sport_id,
                "active": True,
                "capacity": {"$lt": min_players},
            },
            {"_id": 1},
            session=session,
        )
        if undersized_court is not None:
            raise FacilityConfigurationConflict(
                "Player minimum cannot exceed an active court's configured capacity."
            )
        booking = await database["bookings"].find_one(
            {
                "sport_id": sport_id,
                "status": "confirmed",
                "end": {"$gt": datetime.now(timezone.utc)},
                "$or": [
                    {"player_count": {"$lt": min_players}},
                    {"player_count": {"$gt": max_players}},
                ],
            },
            {"_id": 1},
            session=session,
        )
        if booking is not None:
            raise FacilityConfigurationConflict(
                "Player limits cannot invalidate a current or future booking."
            )
        await database["sports"].update_one(
            {"sport_id": sport_id},
            {"$set": {"min_players": min_players, "max_players": max_players}},
            session=session,
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)


async def replace_court_operating_hours(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    weekly_hours: Sequence[OperatingHour],
) -> None:
    hours_by_weekday = _normalize_operating_hours(
        weekly_hours,
        require_nonempty=False,
    )

    async def transaction_body(session: Any) -> None:
        await _bump_revision(
            database, "courts", "court_id", court_id, "configuration_revision", session
        )
        court = await database["courts"].find_one(
            {"court_id": court_id}, {"timezone": 1}, session=session
        )
        if court is None or not court.get("timezone"):
            raise FacilityRecordNotFound("Court timezone is not configured.")
        zone = ZoneInfo(court["timezone"])
        now = datetime.now(timezone.utc)
        cursor = database["bookings"].find(
            {
                "court_id": court_id,
                "status": "confirmed",
                "end": {"$gt": now},
            },
            {"start": 1, "end": 1},
            session=session,
        )
        async for booking in cursor:
            local_start = booking["start"].astimezone(zone)
            local_end = booking["end"].astimezone(zone)
            schedule = hours_by_weekday.get(local_start.weekday())
            if (
                schedule is None
                or local_start.date() != local_end.date()
                or local_start.time().replace(tzinfo=None) < schedule[0]
                or local_end.time().replace(tzinfo=None) > schedule[1]
            ):
                raise FacilityConfigurationConflict(
                    "Operating hours cannot exclude a current or future booking."
                )
        await database["court_operating_hours"].delete_many(
            {"court_id": court_id}, session=session
        )
        if weekly_hours:
            await database["court_operating_hours"].insert_many(
                [
                    {
                        "court_id": court_id,
                        "weekday": entry["weekday"],
                        "opens_at": entry["opens_at"],
                        "closes_at": entry["closes_at"],
                    }
                    for entry in weekly_hours
                ],
                ordered=True,
                session=session,
            )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)


async def add_equipment(
    database: AsyncDatabase[dict[str, Any]],
    equipment_id: str,
    sport_id: str,
    name: str,
    stock: int,
    active: bool = True,
) -> dict[str, Any]:
    if not name.strip() or type(stock) is not int or stock < 0:
        raise ValueError("Equipment name and stock must be valid.")
    if type(active) is not bool:
        raise ValueError("Equipment active state must be boolean.")
    equipment_id = str(UUID(equipment_id))
    sport_id = str(UUID(sport_id))
    if await database["sports"].find_one({"sport_id": sport_id, "active": True}) is None:
        raise FacilityRecordNotFound("Active sport was not found.")
    document = {
        "equipment_id": equipment_id,
        "sport_id": sport_id,
        "name": name.strip(),
        "stock": stock,
        "active": active,
        "allocation_revision": 0,
    }
    await database["equipment_items"].insert_one(document)
    return document


async def set_equipment_stock(
    database: AsyncDatabase[dict[str, Any]],
    equipment_id: str,
    stock: int,
) -> None:
    if type(stock) is not int or stock < 0:
        raise ValueError("Equipment stock cannot be negative.")

    async def transaction_body(session: Any) -> None:
        item = await database["equipment_items"].find_one(
            {"equipment_id": equipment_id},
            {"stock": 1},
            session=session,
        )
        if item is None:
            raise FacilityRecordNotFound("Active equipment item was not found.")
        if type(item.get("stock")) is not int or item["stock"] < 0:
            raise FacilityConfigurationConflict("Current equipment stock is invalid.")
        await _bump_revision(
            database,
            "equipment_items",
            "equipment_id",
            equipment_id,
            "allocation_revision",
            session,
        )
        if stock < item.get("stock", 0):
            booking_ids = await database["equipment_allocations"].distinct(
                "booking_id",
                {"equipment_id": equipment_id, "unit_index": {"$gte": stock}},
                session=session,
            )
            if booking_ids:
                reserved = await database["bookings"].find_one(
                    {
                        "booking_id": {"$in": booking_ids},
                        "status": "confirmed",
                        "end": {"$gt": datetime.now(timezone.utc)},
                    },
                    {"_id": 1},
                    session=session,
                )
                if reserved is not None:
                    raise FacilityConfigurationConflict(
                        "Stock cannot be reduced below units reserved by current or future bookings."
                    )
        await database["equipment_items"].update_one(
            {"equipment_id": equipment_id},
            {"$set": {"stock": stock}},
            session=session,
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)


async def set_equipment_active(
    database: AsyncDatabase[dict[str, Any]],
    equipment_id: str,
    active: bool,
) -> None:
    if type(active) is not bool:
        raise ValueError("Equipment active state must be boolean.")

    async def transaction_body(session: Any) -> None:
        item = await database["equipment_items"].find_one(
            {"equipment_id": equipment_id}, {"active": 1}, session=session
        )
        if item is None:
            raise FacilityRecordNotFound("Equipment item was not found.")
        await _bump_revision(
            database,
            "equipment_items",
            "equipment_id",
            equipment_id,
            "allocation_revision",
            session,
        )
        if not active and item.get("active"):
            booking_ids = await database["equipment_allocations"].distinct(
                "booking_id",
                {"equipment_id": equipment_id},
                session=session,
            )
            if booking_ids:
                reserved = await database["bookings"].find_one(
                    {
                        "booking_id": {"$in": booking_ids},
                        "status": "confirmed",
                        "end": {"$gt": datetime.now(timezone.utc)},
                    },
                    {"_id": 1},
                    session=session,
                )
                if reserved is not None:
                    raise FacilityConfigurationConflict(
                        "Equipment cannot be disabled while it is reserved."
                    )
        await database["equipment_items"].update_one(
            {"equipment_id": equipment_id},
            {"$set": {"active": active}},
            session=session,
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)


async def add_admin_block(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    interval: TimeInterval,
    reason: str | None = None,
    created_by_admin_id: ObjectId | None = None,
) -> str:
    if reason is not None and len(reason) > 500:
        raise ValueError("Block reason cannot exceed 500 characters.")
    block_id = str(uuid4())
    event_id = new_calendar_event_id()

    async def transaction_body(session: Any) -> None:
        await _bump_revision(
            database, "courts", "court_id", court_id, "configuration_revision", session
        )
        booking = await database["bookings"].find_one(
            {
                "court_id": court_id,
                "status": "confirmed",
                "start": {"$lt": interval.end},
                "end": {"$gt": interval.start},
            },
            {"_id": 1},
            session=session,
        )
        if booking is not None:
            raise FacilityConfigurationConflict(
                "An administrative block cannot overlap a current or future booking."
            )
        existing_block = await database["admin_blocks"].find_one(
            {
                "court_id": court_id,
                "start": {"$lt": interval.end},
                "end": {"$gt": interval.start},
                "status": {"$ne": "cancelled"},
            },
            {"_id": 1},
            session=session,
        )
        if existing_block is not None:
            raise FacilityConfigurationConflict(
                "An administrative block cannot overlap another administrative block."
            )
        block = {
            "block_id": block_id,
            "court_id": court_id,
            "start": interval.start,
            "end": interval.end,
            "reason": reason.strip() if reason and reason.strip() else None,
            "status": "active",
            "created_at": datetime.now(timezone.utc),
        }
        if created_by_admin_id is not None:
            block["created_by_admin_id"] = created_by_admin_id
        await database["admin_blocks"].insert_one(block, session=session)
        await enqueue_calendar_event(database, court_id, event_id, session)

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)
    return block_id


async def cancel_admin_block(
    database: AsyncDatabase[dict[str, Any]],
    block_id: str,
    cancelled_by_admin_id: ObjectId,
) -> tuple[dict[str, Any], bool]:
    event_id = new_calendar_event_id()

    async def transaction_body(session: Any) -> tuple[dict[str, Any], bool]:
        block = await database["admin_blocks"].find_one(
            {"block_id": block_id},
            session=session,
        )
        if block is None:
            raise FacilityRecordNotFound("Blockout was not found.")
        if block.get("status", "active") == "cancelled":
            return block, False
        court_id = block["court_id"]
        await _bump_revision(
            database,
            "courts",
            "court_id",
            court_id,
            "configuration_revision",
            session,
        )
        now = datetime.now(timezone.utc)
        result = await database["admin_blocks"].update_one(
            {"block_id": block_id, "status": {"$ne": "cancelled"}},
            {
                "$set": {
                    "status": "cancelled",
                    "cancelled_at": now,
                    "cancelled_by_admin_id": cancelled_by_admin_id,
                }
            },
            session=session,
        )
        if result.matched_count != 1:
            raise FacilityConfigurationConflict("Blockout changed during cancellation.")
        block["status"] = "cancelled"
        block["cancelled_at"] = now
        block["cancelled_by_admin_id"] = cancelled_by_admin_id
        await enqueue_calendar_event(database, court_id, event_id, session)
        return block, True

    async with database.client.start_session() as session:
        return await session.with_transaction(transaction_body)
