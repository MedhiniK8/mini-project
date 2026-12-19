"""Student booking workflow, equipment preview, listing, and cancellation routes."""

import asyncio
from datetime import timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import BulkWriteError, DuplicateKeyError, PyMongoError

from app.config import Settings
from app.contracts.booking import BookingRequest, TimeInterval
from app.contracts.errors import ConflictError
from app.e1_concurrency import InMemoryConcurrencyService
from app.e2_allocation import (
    CalendarEntry,
    CalendarStatus,
    validate_player_count,
    validate_selected_free_interval,
)
from app.e3_persistence.authentication import get_session
from app.e3_persistence.bookings import (
    BookingBlocked,
    BookingConflict,
    BookingNotFound,
    BookingSetupIncomplete,
    CancellationNotAllowed,
    EquipmentUnavailable,
    IdempotencyConflict,
    cancel_booking,
    create_booking,
    list_student_bookings,
    preview_equipment,
    request_fingerprint,
)
from app.e3_persistence.calendar import court_calendar, local_today
from app.e3_persistence.catalog import get_court, get_sport, list_equipment
from app.e3_persistence.mongo import get_database
from app.e4_communication.auth_routes import require_student


router = APIRouter(prefix="/api")


async def _validate_selection(
    database: AsyncDatabase[dict[str, Any]],
    request: BookingRequest,
    user_id: str,
) -> None:
    court = await get_court(database, str(request.court_id))
    if court is None:
        raise HTTPException(status_code=404, detail="Court not found.")
    timezone_name = court.get("timezone")
    if (
        not timezone_name
        or type(court.get("capacity")) is not int
        or court["capacity"] <= 0
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "setup_incomplete",
                "message": "Court availability is not configured yet.",
            },
        )
    start_local = request.interval.start.astimezone(ZoneInfo(timezone_name))
    end_local = request.interval.end.astimezone(ZoneInfo(timezone_name))
    today = local_today(timezone_name)
    if not today <= start_local.date() <= today + timedelta(days=6):
        raise HTTPException(
            status_code=422,
            detail="Bookings are limited to the current day and next six days.",
        )
    if start_local.date() != end_local.date():
        raise HTTPException(
            status_code=422,
            detail="Bookings cannot cross the court's local midnight.",
        )
    calendar = await court_calendar(
        database,
        str(request.court_id),
        today,
        viewer_id=user_id,
    )
    day = next(
        (item for item in calendar["days"] if item["date"] == start_local.date().isoformat()),
        None,
    )
    if day is None or not day["configured"]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "setup_incomplete",
                "message": "Court operating hours are not configured for this date.",
            },
        )
    selected = None
    for entry in day["intervals"]:
        interval = TimeInterval(start=entry["start"], end=entry["end"])
        if (
            interval.start <= request.interval.start
            and interval.end >= request.interval.end
        ):
            selected = CalendarEntry(
                start=interval.start,
                end=interval.end,
                status=CalendarStatus(entry["status"]),
            )
            break
    if selected is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "court_unavailable", "message": "The selected interval is no longer free."},
        )
    if selected.status is CalendarStatus.BLOCKED:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "court_blocked",
                "message": "This interval is blocked by facility administration.",
            },
        )
    if selected.status is not CalendarStatus.FREE:
        raise HTTPException(
            status_code=409,
            detail={"code": "court_booked", "message": "This court interval is already booked."},
        )
    try:
        validate_selected_free_interval(request.interval, selected)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    sport = await get_sport(database, court["sport_id"])
    if (
        sport is None
        or type(sport.get("min_players")) is not int
        or type(sport.get("max_players")) is not int
        or sport["min_players"] <= 0
        or sport["max_players"] < sport["min_players"]
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "setup_incomplete",
                "message": "Player limits for this sport have not been configured.",
            },
        )
    try:
        validate_player_count(
            request.player_count,
            sport["min_players"],
            sport["max_players"],
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if request.player_count > court["capacity"]:
        raise HTTPException(
            status_code=422,
            detail="Player count exceeds the selected court's capacity.",
        )


@router.get("/equipment")
async def equipment_catalog(
    sport_id: UUID,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> list[dict[str, Any]]:
    try:
        return await list_equipment(database, str(sport_id))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Equipment catalog is temporarily unavailable.") from error


@router.post("/bookings/equipment-preview")
async def equipment_availability_preview(
    payload: BookingRequest,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_user: tuple[dict[str, Any], dict[str, Any]] = Depends(require_student),
) -> dict[str, Any]:
    _, user = session_and_user
    try:
        await _validate_selection(database, payload, user["usn"])
        return {"equipment": await preview_equipment(database, payload)}
    except BookingSetupIncomplete as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "setup_incomplete", "message": str(error)},
        ) from error
    except EquipmentUnavailable as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "equipment_unavailable", "message": str(error)},
        ) from error
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Equipment availability is temporarily unavailable.") from error


@router.post("/bookings", status_code=status.HTTP_201_CREATED)
async def create_student_booking(
    payload: BookingRequest,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_user: tuple[dict[str, Any], dict[str, Any]] = Depends(require_student),
) -> dict[str, Any]:
    _, user = session_and_user
    settings: Settings = request.app.state.settings
    service: InMemoryConcurrencyService = request.app.state.concurrency
    lock = None
    try:
        existing = await database["bookings"].find_one(
            {"user_id": user["usn"], "idempotency_key": idempotency_key}
        )
        if existing is not None:
            if existing.get("request_fingerprint") != request_fingerprint(payload):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "idempotency_conflict",
                        "message": "This request key was already used.",
                    },
                )
        else:
            await _validate_selection(database, payload, user["usn"])
            lock = await service.acquire_with_wait(
                payload.interval,
                str(payload.court_id),
                timeout=3.0,
            )
    except ConflictError as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "booking_conflict", "message": str(error)},
        ) from error
    except asyncio.TimeoutError as error:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "booking_busy",
                "message": "The booking system is busy. Please try again.",
            },
        ) from error
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Booking availability is temporarily unavailable.") from error

    try:
        booking = await create_booking(
            database,
            payload,
            user["usn"],
            idempotency_key,
            student=user,
            settings=settings,
        )
    except BookingBlocked as error:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "court_blocked",
                "message": "This interval is blocked by facility administration.",
            },
        ) from error
    except BookingConflict as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "booking_conflict", "message": "The court interval was just booked."},
        ) from error
    except (BulkWriteError, DuplicateKeyError) as error:
        existing = await database["bookings"].find_one(
            {"user_id": user["usn"], "idempotency_key": idempotency_key}
        )
        if existing is not None:
            if existing.get("request_fingerprint") == request_fingerprint(payload):
                booking = existing
            else:
                raise HTTPException(
                    status_code=409,
                    detail={"code": "idempotency_conflict", "message": "This request key was already used."},
                ) from error
        else:
            details = error.details or {}
            if isinstance(error, BulkWriteError):
                duplicate_errors = [
                    item
                    for item in details.get("writeErrors", [])
                    if item.get("code") == 11000
                ]
                if not duplicate_errors:
                    raise HTTPException(
                        status_code=503,
                        detail="Booking could not be committed.",
                    ) from error
                key_pattern = duplicate_errors[0].get("keyPattern", {})
            else:
                key_pattern = details.get("keyPattern", {})
            if "equipment_id" in key_pattern:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "equipment_unavailable",
                        "message": "Requested equipment is no longer available.",
                    },
                ) from error
            raise HTTPException(
                status_code=409,
                detail={"code": "booking_conflict", "message": "The court interval was just booked."},
            ) from error
    except EquipmentUnavailable as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "equipment_unavailable", "message": "Requested equipment is no longer available."},
        ) from error
    except IdempotencyConflict as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "idempotency_conflict", "message": "This request key was already used."},
        ) from error
    except BookingSetupIncomplete as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "setup_incomplete", "message": str(error)},
        ) from error
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Booking could not be committed.") from error
    finally:
        if lock is not None:
            await service.release(lock)
    return jsonable_encoder(
        {
            "booking_id": booking["booking_id"],
            "reference": booking["reference"],
            "sport_id": booking["sport_id"],
            "court_id": booking["court_id"],
            "start": booking["start"],
            "end": booking["end"],
            "player_count": booking["player_count"],
            "equipment": booking["equipment"],
            "status": booking["status"],
        }
    )


@router.get("/bookings/mine")
async def my_bookings(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_user: tuple[dict[str, Any], dict[str, Any]] = Depends(require_student),
) -> list[dict[str, Any]]:
    _, user = session_and_user
    try:
        bookings = await list_student_bookings(database, user["usn"])
        results = []
        for booking in bookings:
            sport = await database["sports"].find_one({"sport_id": booking["sport_id"]})
            court = await database["courts"].find_one({"court_id": booking["court_id"]})
            equipment_ids = [item["equipment_id"] for item in booking.get("equipment", [])]
            equipment_items = await database["equipment_items"].find(
                {"equipment_id": {"$in": equipment_ids}}
            ).to_list(length=len(equipment_ids)) if equipment_ids else []
            names = {item["equipment_id"]: item["name"] for item in equipment_items}
            results.append(
                {
                    "booking_id": booking["booking_id"],
                    "reference": booking["reference"],
                    "sport": sport["name"] if sport else "Unavailable sport",
                    "court_number": court.get("court_number") if court else None,
                    "start": booking["start"],
                    "end": booking["end"],
                    "player_count": booking["player_count"],
                    "equipment": [
                        {
                            "name": names.get(item["equipment_id"], "Unavailable equipment"),
                            "quantity": item["quantity"],
                        }
                        for item in booking.get("equipment", [])
                    ],
                    "status": booking["status"],
                }
            )
        return jsonable_encoder(results)
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Your bookings are temporarily unavailable.") from error


@router.post("/bookings/{booking_id}/cancel")
async def cancel_student_booking(
    booking_id: UUID,
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_user: tuple[dict[str, Any], dict[str, Any]] = Depends(require_student),
) -> dict[str, Any]:
    _, user = session_and_user
    settings: Settings = request.app.state.settings
    booking_key = str(booking_id)
    try:
        booking = await database["bookings"].find_one(
            {"booking_id": booking_key, "user_id": user["usn"]}
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Booking data is temporarily unavailable.") from error
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found.")
    interval = TimeInterval(start=booking["start"], end=booking["end"])
    service: InMemoryConcurrencyService = request.app.state.concurrency
    try:
        lock = await service.acquire_with_wait(interval, booking["court_id"], timeout=3.0)
    except ConflictError as error:
        raise HTTPException(status_code=409, detail="The booking is being updated. Try again shortly.") from error
    except asyncio.TimeoutError as error:
        raise HTTPException(status_code=409, detail="The booking is being updated. Try again shortly.") from error
    try:
        cancelled = await cancel_booking(
            database,
            booking_key,
            user["usn"],
            student=user,
            settings=settings,
        )
    except BookingNotFound as error:
        raise HTTPException(status_code=404, detail="Booking not found.") from error
    except CancellationNotAllowed as error:
        raise HTTPException(
            status_code=409,
            detail="This booking can no longer be cancelled.",
        ) from error
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Cancellation could not be committed.") from error
    finally:
        await service.release(lock)
    return {"booking_id": cancelled["booking_id"], "status": cancelled["status"]}
