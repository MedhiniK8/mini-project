"""Atomic MongoDB booking, minute-claim, equipment, and cancellation operations."""

import hashlib
import json
from datetime import datetime, time, timedelta, timezone
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings
from app.contracts.booking import BookingRequest
from app.e3_persistence.booking_email_notifications import (
    enqueue_booking_cancellation_email,
    enqueue_booking_confirmation_email,
)
from app.e3_persistence.outbox import enqueue_calendar_event, new_calendar_event_id


class BookingConflict(Exception):
    """Raised when a requested court interval is no longer available."""


class BookingBlocked(BookingConflict):
    """Raised when an administrator has blocked the requested court interval."""


class EquipmentUnavailable(Exception):
    """Raised when requested equipment cannot be reserved in full."""


class BookingSetupIncomplete(Exception):
    """Raised when required facility configuration is absent."""


class BookingNotFound(Exception):
    """Raised when a booking does not exist for the authenticated student."""


class CancellationNotAllowed(Exception):
    """Raised when a booking is not eligible for cancellation."""


class IdempotencyConflict(Exception):
    """Raised when a key is reused for different booking details."""


async def ensure_booking_indexes(database: AsyncDatabase[dict[str, Any]]) -> None:
    await database["bookings"].create_index(
        [("booking_id", ASCENDING)], unique=True, name="uq_bookings_id"
    )
    await database["bookings"].create_index(
        [("user_id", ASCENDING), ("idempotency_key", ASCENDING)],
        unique=True,
        name="uq_bookings_user_idempotency",
    )
    await database["bookings"].create_index(
        [("court_id", ASCENDING), ("status", ASCENDING), ("start", ASCENDING)],
        name="ix_bookings_court_start",
    )
    await database["bookings"].create_index(
        [("user_id", ASCENDING), ("start", ASCENDING)],
        name="ix_bookings_user_start",
    )
    await database["slot_claims"].create_index(
        [
            ("court_id", ASCENDING),
            ("slot_date", ASCENDING),
            ("minute_index", ASCENDING),
        ],
        unique=True,
        name="uq_slot_claim_court_minute",
    )
    await database["slot_claims"].create_index(
        [("booking_id", ASCENDING)], name="ix_slot_claim_booking"
    )
    await database["equipment_allocations"].create_index(
        [
            ("equipment_id", ASCENDING),
            ("slot_date", ASCENDING),
            ("minute_index", ASCENDING),
            ("unit_index", ASCENDING),
        ],
        unique=True,
        name="uq_equipment_unit_minute",
    )
    await database["equipment_allocations"].create_index(
        [("booking_id", ASCENDING)], name="ix_equipment_alloc_booking"
    )


def _minute_claims(
    start: datetime,
    end: datetime,
    court_timezone: str,
) -> list[dict[str, Any]]:
    if start.second or start.microsecond or end.second or end.microsecond:
        raise BookingSetupIncomplete("Bookings must start and end on whole-minute boundaries.")
    zone = ZoneInfo(court_timezone)
    if start.astimezone(zone).date() != (end - timedelta(microseconds=1)).astimezone(zone).date():
        raise BookingSetupIncomplete("Bookings cannot cross the court's local midnight.")
    claims: list[dict[str, Any]] = []
    current = start
    while current < end:
        claims.append(
            {
                "slot_date": current.date().isoformat(),
                "minute_index": current.hour * 60 + current.minute,
            }
        )
        current = current.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return claims


def request_fingerprint(request: BookingRequest) -> str:
    body = request.model_dump(mode="json")
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


async def _bump_booking_revisions(
    database: AsyncDatabase[dict[str, Any]],
    court: dict[str, Any],
    sport: dict[str, Any],
    equipment: list[dict[str, Any]],
    session: Any,
) -> None:
    for collection, key, revision in (
        ("courts", "court_id", "configuration_revision"),
        ("sports", "sport_id", "configuration_revision"),
    ):
        record = court if collection == "courts" else sport
        result = await database[collection].update_one(
            {key: record[key]},
            {"$inc": {revision: 1}},
            session=session,
        )
        if result.matched_count != 1:
            raise BookingSetupIncomplete("Facility configuration changed during booking.")

    for item in sorted(equipment, key=lambda entry: entry["equipment_id"]):
        result = await database["equipment_items"].update_one(
            {"equipment_id": item["equipment_id"], "active": True},
            {"$inc": {"allocation_revision": 1}},
            session=session,
        )
        if result.matched_count != 1:
            raise BookingSetupIncomplete("Equipment inventory changed during booking.")


async def _check_booking_configuration(
    database: AsyncDatabase[dict[str, Any]],
    request: BookingRequest,
    session: Any | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    court_id = str(request.court_id)
    court = await database["courts"].find_one(
        {"court_id": court_id, "active": True}, session=session
    )
    if court is None:
        raise BookingSetupIncomplete("The selected court is not configured.")
    sport = await database["sports"].find_one(
        {"sport_id": court["sport_id"], "active": True}, session=session
    )
    if (
        sport is None
        or type(sport.get("min_players")) is not int
        or type(sport.get("max_players")) is not int
        or sport["min_players"] <= 0
        or sport["max_players"] < sport["min_players"]
    ):
        raise BookingSetupIncomplete("Player limits for this sport have not been configured.")
    if (
        type(court.get("capacity")) is not int
        or court["capacity"] <= 0
        or not court.get("timezone")
    ):
        raise BookingSetupIncomplete(
            "Capacity and timezone for this court have not been configured."
        )
    if not sport["min_players"] <= request.player_count <= sport["max_players"]:
        raise BookingSetupIncomplete(
            "The requested player count is outside the sport's configured limits."
        )
    if request.player_count > court["capacity"]:
        raise BookingSetupIncomplete("The requested player count is outside the configured limits.")

    start = request.interval.start
    end = request.interval.end
    blocked = await database["admin_blocks"].find_one(
        {
            "court_id": court_id,
            "start": {"$lt": end},
            "end": {"$gt": start},
            "status": {"$ne": "cancelled"},
        },
        session=session,
    )
    if blocked is not None:
        raise BookingBlocked
    timezone_name = court["timezone"]
    zone = ZoneInfo(timezone_name)
    local_start = start.astimezone(zone)
    local_end = end.astimezone(zone)
    if local_start.date() != local_end.date():
        raise BookingSetupIncomplete("Bookings cannot cross the court's local midnight.")
    weekday = local_start.weekday()
    hours = await database["court_operating_hours"].find_one(
        {"court_id": court_id, "weekday": weekday}, session=session
    )
    if hours is None:
        raise BookingSetupIncomplete("Operating hours have not been configured for this date.")
    try:
        opens_at = time.fromisoformat(hours["opens_at"])
        closes_at = time.fromisoformat(hours["closes_at"])
    except (KeyError, TypeError, ValueError) as error:
        raise BookingSetupIncomplete("Court operating hours are invalid.") from error
    if (
        opens_at.tzinfo is not None
        or closes_at.tzinfo is not None
        or opens_at >= closes_at
    ):
        raise BookingSetupIncomplete("Overnight operating hours are not supported.")
    open_time = datetime.combine(local_start.date(), opens_at, zone)
    close_time = datetime.combine(local_start.date(), closes_at, zone)
    if local_start < open_time or local_end > close_time:
        raise BookingSetupIncomplete("The requested interval is outside court operating hours.")
    if start < datetime.now(timezone.utc):
        raise BookingSetupIncomplete("Bookings cannot be made in the past.")

    requested_ids = [str(item.equipment_id) for item in request.equipment]
    equipment = []
    if requested_ids:
        equipment = await database["equipment_items"].find(
            {
                "equipment_id": {"$in": requested_ids},
                "sport_id": court["sport_id"],
                "active": True,
            },
            session=session,
        ).to_list(length=len(set(requested_ids)))
    if len(equipment) != len(set(requested_ids)):
        raise BookingSetupIncomplete("One or more requested equipment items are not configured.")
    return court, sport, equipment


async def create_booking(
    database: AsyncDatabase[dict[str, Any]],
    request: BookingRequest,
    user_id: str,
    idempotency_key: str,
    *,
    student: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    fingerprint = request_fingerprint(request)
    existing = await database["bookings"].find_one(
        {"user_id": user_id, "idempotency_key": idempotency_key}
    )
    if existing is not None:
        if existing["request_fingerprint"] != fingerprint:
            raise IdempotencyConflict
        return existing

    court, _, _ = await _check_booking_configuration(database, request)
    start = request.interval.start
    end = request.interval.end
    _minute_claims(start, end, court["timezone"])
    booking_id = str(uuid4())
    reference = f"SB-{uuid4().hex[:10].upper()}"
    event_id = new_calendar_event_id()
    now = datetime.now(timezone.utc)
    equipment_requests = [
        {"equipment_id": str(item.equipment_id), "quantity": item.quantity}
        for item in request.equipment
    ]

    async def transaction_body(session: Any) -> dict[str, Any]:
        existing = await database["bookings"].find_one(
            {"user_id": user_id, "idempotency_key": idempotency_key},
            session=session,
        )
        if existing is not None:
            if existing["request_fingerprint"] != fingerprint:
                raise IdempotencyConflict
            return existing

        court, sport, equipment = await _check_booking_configuration(
            database, request, session=session
        )
        await _bump_booking_revisions(database, court, sport, equipment, session)
        equipment_by_id = {item["equipment_id"]: item for item in equipment}
        minute_claims = _minute_claims(start, end, court["timezone"])
        keys_by_date: dict[str, set[int]] = {}
        for claim in minute_claims:
            keys_by_date.setdefault(claim["slot_date"], set()).add(claim["minute_index"])
        await database["slot_claims"].insert_many(
            [
                {
                    "court_id": str(request.court_id),
                    **claim,
                    "booking_id": booking_id,
                    "created_at": now,
                }
                for claim in minute_claims
            ],
            ordered=True,
            session=session,
        )

        allocation_documents: list[dict[str, Any]] = []
        for item in equipment_requests:
            inventory = equipment_by_id[item["equipment_id"]]
            stock = inventory.get("stock")
            if not isinstance(stock, int) or stock < 0:
                raise BookingSetupIncomplete("Equipment inventory is not configured.")
            cursor = database["equipment_allocations"].find(
                {
                    "equipment_id": item["equipment_id"],
                    "slot_date": {"$in": list(keys_by_date)},
                },
                session=session,
            )
            occupied: dict[tuple[str, int], set[int]] = {}
            async for allocation in cursor:
                occupied.setdefault(
                    (allocation["slot_date"], allocation["minute_index"]), set()
                ).add(allocation["unit_index"])
            available_units = set(range(stock))
            for claim in minute_claims:
                available_units.difference_update(
                    occupied.get((claim["slot_date"], claim["minute_index"]), set())
                )
            chosen = sorted(available_units)[: item["quantity"]]
            if len(chosen) != item["quantity"]:
                raise EquipmentUnavailable
            for claim in minute_claims:
                for unit_index in chosen:
                    allocation_documents.append(
                        {
                            "equipment_id": item["equipment_id"],
                            "slot_date": claim["slot_date"],
                            "minute_index": claim["minute_index"],
                            "unit_index": unit_index,
                            "booking_id": booking_id,
                        }
                    )
        if allocation_documents:
            await database["equipment_allocations"].insert_many(
                allocation_documents,
                ordered=True,
                session=session,
            )

        booking = {
            "booking_id": booking_id,
            "reference": reference,
            "user_id": user_id,
            "sport_id": court["sport_id"],
            "court_id": str(request.court_id),
            "start": start,
            "end": end,
            "player_count": request.player_count,
            "equipment": equipment_requests,
            "status": "confirmed",
            "idempotency_key": idempotency_key,
            "request_fingerprint": fingerprint,
            "created_at": now,
        }
        await database["bookings"].insert_one(booking, session=session)
        await enqueue_booking_confirmation_email(
            database,
            booking=booking,
            student=student,
            sport=sport,
            court=court,
            equipment=equipment,
            settings=settings,
            session=session,
        )
        await enqueue_calendar_event(database, booking["court_id"], event_id, session)
        return booking

    async with database.client.start_session() as session:
        return await session.with_transaction(transaction_body)


async def preview_equipment(
    database: AsyncDatabase[dict[str, Any]],
    request: BookingRequest,
) -> list[dict[str, Any]]:
    court, _, equipment = await _check_booking_configuration(database, request)
    if not request.equipment:
        return []
    claims = _minute_claims(
        request.interval.start,
        request.interval.end,
        court["timezone"],
    )
    dates = sorted({claim["slot_date"] for claim in claims})
    equipment_by_id = {item["equipment_id"]: item for item in equipment}
    previews = []
    for item in request.equipment:
        equipment_id = str(item.equipment_id)
        inventory = equipment_by_id[equipment_id]
        stock = inventory.get("stock")
        if not isinstance(stock, int) or stock < 0:
            raise BookingSetupIncomplete("Equipment inventory is not configured.")
        cursor = database["equipment_allocations"].find(
            {"equipment_id": equipment_id, "slot_date": {"$in": dates}}
        )
        occupied: dict[tuple[str, int], set[int]] = {}
        async for allocation in cursor:
            occupied.setdefault(
                (allocation["slot_date"], allocation["minute_index"]), set()
            ).add(allocation["unit_index"])
        available_units = set(range(stock))
        for claim in claims:
            available_units.difference_update(
                occupied.get((claim["slot_date"], claim["minute_index"]), set())
            )
        previews.append(
            {
                "equipment_id": equipment_id,
                "name": inventory["name"],
                "requested": item.quantity,
                "available": len(available_units),
                "is_available": len(available_units) >= item.quantity,
            }
        )
    return previews


async def cancel_booking(
    database: AsyncDatabase[dict[str, Any]],
    booking_id: str,
    user_id: str,
    *,
    student: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    event_id = new_calendar_event_id()

    async def transaction_body(session: Any) -> dict[str, Any]:
        booking = await database["bookings"].find_one(
            {"booking_id": booking_id, "user_id": user_id},
            session=session,
        )
        if booking is None:
            raise BookingNotFound
        if booking["status"] == "cancelled":
            return booking
        if booking["status"] != "confirmed" or booking["start"] <= datetime.now(timezone.utc):
            raise CancellationNotAllowed
        court_id = booking.get("court_id")
        if court_id:
            await database["courts"].update_one(
                {"court_id": court_id},
                {"$inc": {"configuration_revision": 1}},
                session=session,
            )
        for item in sorted(booking.get("equipment", []), key=lambda entry: entry["equipment_id"]):
            await database["equipment_items"].update_one(
                {"equipment_id": item["equipment_id"]},
                {"$inc": {"allocation_revision": 1}},
                session=session,
            )
        result = await database["bookings"].update_one(
            {"booking_id": booking_id, "user_id": user_id, "status": "confirmed"},
            {"$set": {"status": "cancelled", "cancelled_at": datetime.now(timezone.utc)}},
            session=session,
        )
        if result.matched_count != 1:
            raise CancellationNotAllowed
        await database["slot_claims"].delete_many(
            {"booking_id": booking_id}, session=session
        )
        await database["equipment_allocations"].delete_many(
            {"booking_id": booking_id}, session=session
        )
        booking["status"] = "cancelled"
        sport = await database["sports"].find_one(
            {"sport_id": booking["sport_id"]}, session=session
        )
        court = (
            await database["courts"].find_one({"court_id": court_id}, session=session)
            if court_id
            else None
        )
        await enqueue_booking_cancellation_email(
            database,
            booking=booking,
            student=student,
            sport=sport,
            court=court,
            settings=settings,
            session=session,
        )
        if court_id:
            await enqueue_calendar_event(database, court_id, event_id, session)
        return booking

    async with database.client.start_session() as session:
        return await session.with_transaction(transaction_body)


async def list_student_bookings(
    database: AsyncDatabase[dict[str, Any]],
    user_id: str,
) -> list[dict[str, Any]]:
    cursor = database["bookings"].find({"user_id": user_id}).sort("start", ASCENDING)
    return [document async for document in cursor]
