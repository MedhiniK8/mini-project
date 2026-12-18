"""Authoritative MongoDB reads composed by the E2 calendar engine."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.contracts.booking import TimeInterval
from pymongo.asynchronous.database import AsyncDatabase

from app.e2_allocation import (
    Reservation,
    build_day_calendar,
)


async def court_calendar(
    database: AsyncDatabase[dict[str, Any]],
    court_id: str,
    start_day: date,
    viewer_id: str | None,
) -> dict[str, Any]:
    court = await database["courts"].find_one({"court_id": court_id, "active": True})
    if court is None:
        return {"configured": False, "days": []}
    timezone_name = court.get("timezone")
    if not timezone_name:
        return {"configured": False, "days": []}
    zone = ZoneInfo(timezone_name)
    days = []
    for offset in range(7):
        day = start_day + timedelta(days=offset)
        operating = await database["court_operating_hours"].find_one(
            {"court_id": court_id, "weekday": day.weekday()}
        )
        if operating is None:
            days.append({"date": day.isoformat(), "configured": False, "intervals": []})
            continue
        try:
            opens_at = time.fromisoformat(operating["opens_at"])
            closes_at = time.fromisoformat(operating["closes_at"])
        except (KeyError, TypeError, ValueError):
            days.append({"date": day.isoformat(), "configured": False, "intervals": []})
            continue
        if (
            opens_at.tzinfo is not None
            or closes_at.tzinfo is not None
            or opens_at >= closes_at
        ):
            days.append({"date": day.isoformat(), "configured": False, "intervals": []})
            continue

        window_start = datetime.combine(day, opens_at, zone).astimezone(timezone.utc)
        window_end = datetime.combine(day, closes_at, zone).astimezone(timezone.utc)
        bookings = await database["bookings"].find(
            {
                "court_id": court_id,
                "status": "confirmed",
                "start": {"$lt": window_end},
                "end": {"$gt": window_start},
            }
        ).to_list()
        blocks = await database["admin_blocks"].find(
            {
                "court_id": court_id,
                "start": {"$lt": window_end},
                "end": {"$gt": window_start},
                "status": {"$ne": "cancelled"},
            }
        ).to_list()
        reservations = [
            Reservation(
            interval=TimeInterval(start=item["start"], end=item["end"]),
                owner_id=item.get("user_id"),
            )
            for item in bookings
        ]
        reservations.extend(
            Reservation(
                interval=TimeInterval(start=item["start"], end=item["end"]),
                blocked=True,
            )
            for item in blocks
        )
        entries = build_day_calendar(
            day,
            opens_at,
            closes_at,
            timezone_name,
            reservations,
            viewer_id,
        )
        days.append(
            {
                "date": day.isoformat(),
                "configured": True,
                "intervals": [
                    {
                        "start": entry.start.isoformat(),
                        "end": entry.end.isoformat(),
                        "status": entry.status.value,
                    }
                    for entry in entries
                ],
            }
        )
    return {
        "configured": True,
        "court_id": court_id,
        "sport_id": court["sport_id"],
        "timezone": timezone_name,
        "days": days,
    }


def local_today(timezone_name: str) -> date:
    return datetime.now(ZoneInfo(timezone_name)).date()
