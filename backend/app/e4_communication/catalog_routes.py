"""Public, MongoDB-backed sports, court, and calendar endpoints."""

import logging
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.e3_persistence.calendar import court_calendar, local_today
from app.e3_persistence.catalog import list_courts, list_sports
from app.e3_persistence.mongo import get_database
from app.e4_communication.auth_routes import optional_student
from app.e3_persistence.announcements import (
    effective_announcement_title,
    effective_announcement_published_at,
    list_public_event_visible_announcements,
    list_public_recent_announcements,
)


router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)


@router.get("/site-info")
async def site_information() -> dict[str, str]:
    return {
        "name": "CourtSide",
        "description": "A student-focused sports venue and equipment booking system.",
    }


@router.get("/announcements/active")
async def active_student_announcements(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> list[dict[str, Any]]:
    try:
        documents = await list_public_recent_announcements(database)
    except PyMongoError as error:
        raise HTTPException(
            status_code=503,
            detail="Announcements are temporarily unavailable.",
        ) from error
    results = []
    for document in documents:
        results.append({
            "announcement_id": document["announcement_id"],
            "title": effective_announcement_title(document),
            "content": document["content"],
            "start_at": document["start_at"].isoformat(),
            "end_at": document["end_at"].isoformat(),
            "published_at": effective_announcement_published_at(document).isoformat(),
        })
    return results


@router.get("/announcements/public")
async def public_event_visible_announcements(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> list[dict[str, Any]]:
    """Public Announcements page feed; Home continues using the seven-day feed above."""
    try:
        documents = await list_public_event_visible_announcements(database)
    except PyMongoError as error:
        raise HTTPException(
            status_code=503,
            detail="Announcements are temporarily unavailable.",
        ) from error
    return [
        {
            "announcement_id": document["announcement_id"],
            "title": effective_announcement_title(document),
            "content": document["content"],
            "start_at": document["start_at"].isoformat(),
            "end_at": document["end_at"].isoformat(),
            "published_at": effective_announcement_published_at(document).isoformat(),
        }
        for document in documents
    ]


@router.get("/sports")
async def sports(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> list[dict[str, Any]]:
    try:
        return await list_sports(database)
    except PyMongoError as error:
        logger.exception("MongoDB sports catalog read failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sports catalog is temporarily unavailable.",
        ) from error


@router.get("/sports/{sport_id}/courts")
async def courts_for_sport(
    sport_id: UUID,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> list[dict[str, Any]]:
    try:
        return await list_courts(database, str(sport_id))
    except PyMongoError as error:
        logger.exception("MongoDB court catalog read failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Court catalog is temporarily unavailable.",
        ) from error


@router.get("/courts/{court_id}/calendar")
async def court_calendar_view(
    court_id: UUID,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    user: dict[str, Any] | None = Depends(optional_student),
) -> dict[str, Any]:
    try:
        court = await database["courts"].find_one(
            {"court_id": str(court_id), "active": True}
        )
        if court is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Court not found.",
            )
        timezone_name = court.get("timezone")
        if not timezone_name:
            return {"configured": False, "court_id": str(court_id), "days": []}
        return await court_calendar(
            database,
            str(court_id),
            local_today(timezone_name),
            viewer_id=user["usn"] if user else None,
        )
    except PyMongoError as error:
        logger.exception("MongoDB court availability read failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Court availability is temporarily unavailable.",
        ) from error
    except (ValueError, KeyError, TypeError, ZoneInfoNotFoundError) as error:
        logger.exception("Court calendar contains invalid persisted data")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "calendar_data_invalid",
                "message": "Court availability is temporarily inconsistent. Please try again later.",
            },
        ) from error
