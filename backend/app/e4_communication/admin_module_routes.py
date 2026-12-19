"""Admin dashboard, announcements, bookings, blockouts, courts and equipment APIs."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.contracts.booking import TimeInterval
from app.e3_persistence.announcements import (
    create_announcement,
    delete_announcement,
    list_active_announcements,
    list_announcements,
    update_announcement,
)
from app.e3_persistence.facility import (
    FacilityConfigurationConflict,
    FacilityRecordNotFound,
    add_admin_block,
    add_court_with_operating_hours,
    add_equipment,
    cancel_admin_block,
    set_court_capacity,
    set_court_active,
    set_court_timezone,
    set_equipment_active,
    set_equipment_stock,
    replace_court_operating_hours,
    set_sport_player_limits,
)
from app.e3_persistence.mongo import get_database
from app.e4_communication.admin_routes import require_admin


router = APIRouter(prefix="/api/admin", tags=["administration"])


class AnnouncementPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, max_length=180)
    content: str = Field(min_length=1, max_length=5000)
    start_at: datetime
    end_at: datetime

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Announcement content cannot be empty")
        return value

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def validate_dates(self) -> "AnnouncementPayload":
        if self.start_at.tzinfo is None or self.end_at.tzinfo is None:
            raise ValueError("Start and end dates must include timezone offsets")
        if self.end_at <= self.start_at:
            raise ValueError("End date must be later than start date")
        return self


class BlockoutPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sport_id: UUID
    court_id: UUID
    start: datetime
    end: datetime
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_dates(self) -> "BlockoutPayload":
        if self.start.tzinfo is None or self.end.tzinfo is None:
            raise ValueError("Start and end dates must include timezone offsets")
        if self.end <= self.start:
            raise ValueError("End date must be later than start date")
        return self


class OperatingHourPayload(BaseModel):
    weekday: int = Field(strict=True, ge=0, le=6)
    opens_at: str = Field(pattern=r"^\d{2}:\d{2}$")
    closes_at: str = Field(pattern=r"^\d{2}:\d{2}$")


class OperatingHoursPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hours: list[OperatingHourPayload] = Field(min_length=1)


class CourtCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sport_id: UUID
    court_number: str | int
    court_name: str = Field(min_length=1, max_length=100)
    capacity: int = Field(strict=True, gt=0)
    timezone: str
    active: bool = True
    operating_hours: list[OperatingHourPayload] = Field(min_length=1)

    @field_validator("court_name")
    @classmethod
    def trim_court_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Court name cannot be blank.")
        return value


class CourtActivePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool


class CourtCapacityPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capacity: int = Field(strict=True, gt=0)


class SportPlayerLimitsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_players: int = Field(strict=True, gt=0)
    max_players: int = Field(strict=True, gt=0)

    @model_validator(mode="after")
    def maximum_covers_minimum(self) -> "SportPlayerLimitsPayload":
        if self.max_players < self.min_players:
            raise ValueError("Maximum players must be greater than or equal to minimum players.")
        return self


class CourtTimezonePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timezone: str


class EquipmentCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sport_id: UUID
    name: str = Field(min_length=1, max_length=100)
    stock: int = Field(strict=True, ge=0)
    active: bool = True


class EquipmentStockPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stock: int = Field(strict=True, ge=0)


class EquipmentActivePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    active: bool


@router.get("/bookings")
async def get_admin_bookings(
    booking_date: date | None = Query(default=None, alias="date"),
    sport_id: UUID | None = Query(default=None),
    court_id: UUID | None = Query(default=None),
    booking_status: str | None = Query(default=None, alias="status"),
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> list[dict[str, Any]]:
    zone = ZoneInfo("Asia/Kolkata")
    now = datetime.now(zone)
    window_start = datetime.combine(now.date(), time.min, zone).astimezone(timezone.utc)
    window_end = datetime.combine(now.date() + timedelta(days=7), time.min, zone).astimezone(
        timezone.utc
    )
    if booking_date is not None:
        day_start = datetime.combine(booking_date, time.min, zone).astimezone(timezone.utc)
        day_end = (datetime.combine(booking_date, time.min, zone) + timedelta(days=1)).astimezone(
            timezone.utc
        )
        window_start = max(window_start, day_start)
        window_end = min(window_end, day_end)
    if booking_status is not None and booking_status not in {"confirmed", "cancelled"}:
        raise HTTPException(status_code=422, detail="Booking status filter is invalid.")
    query: dict[str, Any] = {
        "start": {"$gte": window_start, "$lt": window_end},
    }
    if sport_id is not None:
        query["sport_id"] = str(sport_id)
    if court_id is not None:
        query["court_id"] = str(court_id)
    if booking_status in {"confirmed", "cancelled"}:
        query["status"] = booking_status
    bookings = await database["bookings"].find(query).sort("start", 1).to_list(length=5000)
    results = []
    for booking in bookings:
        student = await database["users"].find_one({"usn": booking["user_id"]})
        sport = await database["sports"].find_one({"sport_id": booking["sport_id"]})
        court = await database["courts"].find_one({"court_id": booking["court_id"]})
        court_timezone = (court.get("timezone") if court else None) or "Asia/Kolkata"
        try:
            display_zone = ZoneInfo(court_timezone)
        except (ZoneInfoNotFoundError, TypeError, ValueError):
            display_zone = zone
        equipment_ids = [item["equipment_id"] for item in booking.get("equipment", [])]
        equipment_items = await database["equipment_items"].find(
            {"equipment_id": {"$in": equipment_ids}}
        ).to_list(length=len(equipment_ids)) if equipment_ids else []
        equipment_names = {item["equipment_id"]: item["name"] for item in equipment_items}
        results.append({
            "booking_id": booking["booking_id"],
            "reference": booking["reference"],
            "student_name": student["full_name"] if student else "Unavailable student",
            "student_usn": booking["user_id"],
            "sport": sport["name"] if sport else "Unavailable sport",
            "court": court.get("court_number") if court else "Unavailable court",
            "booking_date": booking["start"].astimezone(display_zone).date().isoformat(),
            "start": booking["start"].isoformat(),
            "end": booking["end"].isoformat(),
            "timezone": str(display_zone),
            "status": booking["status"],
            "equipment": [
                {
                    "name": equipment_names.get(item["equipment_id"], "Unavailable equipment"),
                    "quantity": item["quantity"],
                }
                for item in booking.get("equipment", [])
            ],
            "created_at": booking["created_at"].isoformat(),
        })
    return results


@router.put("/sports/{sport_id}/player-limits")
async def update_admin_sport_player_limits(
    sport_id: UUID,
    payload: SportPlayerLimitsPayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        await set_sport_player_limits(
            database,
            str(sport_id),
            payload.min_players,
            payload.max_players,
        )
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail="Sport was not found.") from error
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Sport configuration could not be updated.") from error
    return {
        "sport_id": str(sport_id),
        "min_players": payload.min_players,
        "max_players": payload.max_players,
    }


@router.put("/courts/{court_id}/capacity")
async def update_admin_court_capacity(
    court_id: UUID,
    payload: CourtCapacityPayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        await set_court_capacity(database, str(court_id), payload.capacity)
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail="Court was not found.") from error
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Court capacity could not be updated.") from error
    return {"court_id": str(court_id), "capacity": payload.capacity}


@router.get("/dashboard")
async def dashboard(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    seven_days = now + timedelta(days=7)
    active_announcements = await list_active_announcements(database)
    active_blocks = await database["admin_blocks"].find(
        {"status": {"$ne": "cancelled"}, "end": {"$gt": now}}
    ).to_list(length=1000)
    upcoming = await database["bookings"].count_documents(
        {"status": "confirmed", "start": {"$gte": now, "$lt": seven_days}}
    )
    return {
        "total_students": await database["users"].count_documents({}),
        "total_admins": await database["admins"].count_documents({"deleted": {"$ne": True}}),
        "total_sports": await database["sports"].count_documents({"active": True}),
        "total_courts": await database["courts"].count_documents({"active": True}),
        "total_equipment": await database["equipment_items"].count_documents({"active": True}),
        "upcoming_bookings": upcoming,
        "active_announcements": len(active_announcements),
        "active_blockouts": len(active_blocks),
    }


@router.post("/announcements", status_code=201)
async def create_admin_announcement(
    payload: AnnouncementPayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    _session, admin = session_and_admin
    start_at = payload.start_at.astimezone(timezone.utc)
    end_at = payload.end_at.astimezone(timezone.utc)
    try:
        document = await create_announcement(
            database,
            admin["_id"],
            payload.content,
            start_at,
            end_at,
            payload.title,
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Announcement could not be created.") from error
    document["_id"] = str(document["_id"]) if "_id" in document else None
    document["created_by_user_id"] = str(document["created_by_user_id"])
    return document


@router.get("/announcements")
async def get_admin_announcements(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> list[dict[str, Any]]:
    documents = await list_announcements(database)
    for document in documents:
        document["_id"] = str(document["_id"])
        document["created_by_user_id"] = str(document["created_by_user_id"])
    return documents


@router.get("/announcements/active")
async def get_active_admin_announcements(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> list[dict[str, Any]]:
    documents = await list_active_announcements(database)
    for document in documents:
        document["_id"] = str(document["_id"])
        document["created_by_user_id"] = str(document["created_by_user_id"])
    return documents


@router.put("/announcements/{announcement_id}")
async def edit_admin_announcement(
    announcement_id: str,
    payload: AnnouncementPayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    _session, admin = session_and_admin
    try:
        document = await update_announcement(
            database,
            announcement_id,
            admin["_id"],
            payload.content,
            payload.start_at.astimezone(timezone.utc),
            payload.end_at.astimezone(timezone.utc),
            payload.title,
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Announcement could not be updated.") from error
    if document is None:
        raise HTTPException(status_code=404, detail="Announcement not found.")
    document["_id"] = str(document["_id"])
    document["created_by_user_id"] = str(document["created_by_user_id"])
    return document


@router.delete("/announcements/{announcement_id}", status_code=204)
async def remove_admin_announcement(
    announcement_id: str,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
):
    _session, admin = session_and_admin
    try:
        document = await delete_announcement(database, announcement_id, admin["_id"])
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Announcement could not be deleted.") from error
    if document is None:
        raise HTTPException(status_code=404, detail="Announcement not found.")
    return None


@router.get("/blockouts")
async def list_blockouts(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> list[dict[str, Any]]:
    blocks = await database["admin_blocks"].find().sort("start", 1).to_list(length=5000)
    results = []
    for block in blocks:
        court = await database["courts"].find_one({"court_id": block["court_id"]})
        sport = await database["sports"].find_one({"sport_id": court["sport_id"]}) if court else None
        results.append({
            "blockout_id": block["block_id"],
            "sport": sport["name"] if sport else "Unavailable sport",
            "court": court.get("court_number") if court else "Unavailable court",
            "court_id": block["court_id"],
            "start": block["start"].isoformat(),
            "end": block["end"].isoformat(),
            "reason": block.get("reason"),
            "status": "cancelled" if block.get("status") == "cancelled" else "active",
            "created_at": block["created_at"].isoformat(),
            "cancelled_at": block["cancelled_at"].isoformat() if block.get("cancelled_at") else None,
            "cancelled_by_admin_id": str(block["cancelled_by_admin_id"]) if block.get("cancelled_by_admin_id") else None,
        })
    return results


@router.post("/blockouts", status_code=201)
async def create_blockout(
    payload: BlockoutPayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    _session, admin = session_and_admin
    court = await database["courts"].find_one({"court_id": str(payload.court_id), "active": True})
    if court is None:
        raise HTTPException(status_code=404, detail="Court not found.")
    if court["sport_id"] != str(payload.sport_id):
        raise HTTPException(status_code=400, detail="Court does not belong to the selected sport.")
    interval = TimeInterval(
        start=payload.start.astimezone(timezone.utc),
        end=payload.end.astimezone(timezone.utc),
    )
    try:
        block_id = await add_admin_block(
            database,
            str(payload.court_id),
            interval,
            payload.reason,
            admin["_id"],
        )
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    except (ValueError, FacilityRecordNotFound) as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Blockout could not be created.") from error
    block = await database["admin_blocks"].find_one({"block_id": block_id})
    if block is None:
        raise HTTPException(status_code=500, detail="Created blockout could not be retrieved.")
    block["_id"] = str(block["_id"]) if block.get("_id") else None
    block["created_by_admin_id"] = (
        str(block["created_by_admin_id"]) if block.get("created_by_admin_id") else None
    )
    return block


@router.post("/blockouts/{blockout_id}/cancel")
async def cancel_blockout(
    blockout_id: str,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    session_and_admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    _session, admin = session_and_admin
    try:
        block, _changed = await cancel_admin_block(database, blockout_id, admin["_id"])
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Blockout could not be cancelled.") from error
    block["_id"] = str(block["_id"]) if block.get("_id") else None
    block["created_by_admin_id"] = (
        str(block["created_by_admin_id"]) if block.get("created_by_admin_id") else None
    )
    block["cancelled_by_admin_id"] = str(block["cancelled_by_admin_id"]) if block.get("cancelled_by_admin_id") else None
    block["status"] = block.get("status", "active")
    return block


@router.get("/courts")
async def list_admin_courts(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> list[dict[str, Any]]:
    courts = await database["courts"].find().sort("court_number", 1).to_list(length=5000)
    results = []
    for court in courts:
        sport = await database["sports"].find_one({"sport_id": court["sport_id"]})
        hours = await database["court_operating_hours"].find({"court_id": court["court_id"]}).sort("weekday", 1).to_list(length=7)
        results.append({
            "court_id": court["court_id"],
            "sport_id": court["sport_id"],
            "sport": sport["name"] if sport else "Unavailable sport",
            "court_name": court.get("court_name") or str(court["court_number"]),
            "court_number": court["court_number"],
            "capacity": court.get("capacity"),
            "timezone": court.get("timezone"),
            "active": court.get("active", True),
            "operating_hours": [
                {"weekday": item["weekday"], "opens_at": item["opens_at"], "closes_at": item["closes_at"]}
                for item in hours
            ],
        })
    return results


@router.post("/courts", status_code=201)
async def create_court(
    payload: CourtCreatePayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        ZoneInfo(payload.timezone)
        court_id = str(UUID(str(uuid4())))
        court = await add_court_with_operating_hours(
            database,
            court_id,
            str(payload.sport_id),
            payload.court_number,
            payload.court_name,
            payload.capacity,
            payload.timezone,
            [
                {
                    "weekday": item.weekday,
                    "opens_at": item.opens_at,
                    "closes_at": item.closes_at,
                }
                for item in payload.operating_hours
            ],
            payload.active,
        )
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise HTTPException(status_code=422, detail=str(error))
    except DuplicateKeyError as error:
        raise HTTPException(status_code=409, detail="A court with this sport and number already exists.") from error
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Court could not be created.") from error
    return court


@router.put("/courts/{court_id}/active")
async def update_court_active(
    court_id: UUID,
    payload: CourtActivePayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        await set_court_active(database, str(court_id), payload.active)
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Court status could not be updated.") from error
    return {"court_id": str(court_id), "active": payload.active}


@router.put("/courts/{court_id}/timezone")
async def update_court_timezone(
    court_id: UUID,
    payload: CourtTimezonePayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        await set_court_timezone(database, str(court_id), payload.timezone)
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Court timezone could not be updated.") from error
    return {"court_id": str(court_id), "timezone": payload.timezone}


@router.put("/courts/{court_id}/hours")
async def update_court_hours(
    court_id: UUID,
    payload: OperatingHoursPayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    weekly_hours = [
        {"weekday": item.weekday, "opens_at": item.opens_at, "closes_at": item.closes_at}
        for item in payload.hours
    ]
    try:
        await replace_court_operating_hours(database, str(court_id), weekly_hours)
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Court operating hours could not be updated.") from error
    return {"court_id": str(court_id), "operating_hours": weekly_hours}


@router.get("/sports")
async def list_admin_sports(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> list[dict[str, Any]]:
    sports = await database["sports"].find().sort("name", 1).to_list(length=500)
    results = []
    for sport in sports:
        courts = await database["courts"].find({"sport_id": sport["sport_id"]}).sort("court_number", 1).to_list(length=500)
        results.append({
            "sport_id": sport["sport_id"],
            "name": sport["name"],
            "description": sport.get("description", ""),
            "active": sport.get("active", True),
            "min_players": sport.get("min_players"),
            "max_players": sport.get("max_players"),
            "courts": [
                {"court_id": court["court_id"], "court_number": court["court_number"], "active": court.get("active", True)}
                for court in courts
            ],
        })
    return results


@router.get("/equipment")
async def list_admin_equipment(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> list[dict[str, Any]]:
    items = await database["equipment_items"].find().sort("name", 1).to_list(length=5000)
    results = []
    for item in items:
        sport = await database["sports"].find_one({"sport_id": item["sport_id"]})
        results.append({
            "equipment_id": item["equipment_id"],
            "sport_id": item["sport_id"],
            "sport": sport["name"] if sport else "Unavailable sport",
            "name": item["name"],
            "stock": item.get("stock"),
            "active": item.get("active", True),
        })
    return results


@router.post("/equipment", status_code=201)
async def create_equipment(
    payload: EquipmentCreatePayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        equipment = await add_equipment(
            database,
            str(UUID(str(uuid4()))),
            str(payload.sport_id),
            payload.name,
            payload.stock,
            payload.active,
        )
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Equipment could not be added.") from error
    return equipment


@router.put("/equipment/{equipment_id}/stock")
async def update_equipment_stock(
    equipment_id: UUID,
    payload: EquipmentStockPayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        await set_equipment_stock(database, str(equipment_id), payload.stock)
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Equipment stock could not be updated.") from error
    return {"equipment_id": str(equipment_id), "stock": payload.stock}


@router.put("/equipment/{equipment_id}/active")
async def update_equipment_active(
    equipment_id: UUID,
    payload: EquipmentActivePayload,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    _admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> dict[str, Any]:
    try:
        await set_equipment_active(database, str(equipment_id), payload.active)
    except FacilityRecordNotFound as error:
        raise HTTPException(status_code=404, detail=str(error))
    except FacilityConfigurationConflict as error:
        raise HTTPException(status_code=409, detail=str(error))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Equipment status could not be updated.") from error
    return {"equipment_id": str(equipment_id), "active": payload.active}
