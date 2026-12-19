"""Transactional booking email outbox events."""

from typing import Any
from zoneinfo import ZoneInfo

from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings
from app.e3_persistence.email_outbox import enqueue_email
from app.e4_communication.email_templates import (
    booking_cancellation_email,
    booking_confirmation_email,
)


def _booking_display_times(
    booking: dict[str, Any], court: dict[str, Any]
) -> tuple[str, str, str, str]:
    timezone_name = court.get("timezone") or "UTC"
    zone = ZoneInfo(timezone_name)
    start = booking["start"].astimezone(zone)
    end = booking["end"].astimezone(zone)
    return (
        start.strftime("%A, %d %B %Y"),
        start.strftime("%I:%M %p").lstrip("0"),
        end.strftime("%I:%M %p").lstrip("0"),
        start.tzname() or timezone_name,
    )


def _court_label(court: dict[str, Any] | None) -> str:
    if court is None:
        return "Court details unavailable"
    number = court.get("court_number")
    name = court.get("court_name")
    label = f"Court {number}" if number is not None else "Court"
    return f"{label} - {name}" if name else label


def _email_recipient(student: dict[str, Any]) -> str:
    recipient = student["email"]
    if not isinstance(recipient, str) or not recipient.strip():
        raise ValueError("The registered student email is unavailable.")
    return recipient.strip().lower()


async def enqueue_booking_confirmation_email(
    database: AsyncDatabase[dict[str, Any]],
    *,
    booking: dict[str, Any],
    student: dict[str, Any],
    sport: dict[str, Any],
    court: dict[str, Any],
    equipment: list[dict[str, Any]],
    settings: Settings,
    session: Any,
) -> bool:
    booking_date, start_time, end_time, timezone_label = _booking_display_times(
        booking, court
    )
    names = {item["equipment_id"]: item["name"] for item in equipment}
    equipment_details = [
        f'{names[item["equipment_id"]]} - quantity {item["quantity"]}'
        for item in booking.get("equipment", [])
    ]
    content = booking_confirmation_email(
        student_name=student["full_name"],
        booking_reference=booking["reference"],
        sport_name=sport["name"],
        court_label=_court_label(court),
        booking_date=booking_date,
        start_time=start_time,
        end_time=end_time,
        timezone_label=timezone_label,
        equipment_details=equipment_details,
        booking_status=booking["status"],
    )
    return await enqueue_email(
        database,
        event_key=f"booking-confirmation:{booking['booking_id']}",
        recipient=_email_recipient(student),
        category="booking_confirmation",
        content=content,
        settings=settings,
        session=session,
    )


async def enqueue_booking_cancellation_email(
    database: AsyncDatabase[dict[str, Any]],
    *,
    booking: dict[str, Any],
    student: dict[str, Any],
    sport: dict[str, Any] | None,
    court: dict[str, Any] | None,
    settings: Settings,
    session: Any,
) -> bool:
    timezone_name = court.get("timezone") if court else None
    booking_date, start_time, end_time, timezone_label = _booking_display_times(
        booking, court or {"timezone": timezone_name or "UTC"}
    )
    content = booking_cancellation_email(
        student_name=student["full_name"],
        booking_reference=booking["reference"],
        sport_name=sport["name"] if sport else "Sport details unavailable",
        court_label=_court_label(court),
        booking_date=booking_date,
        start_time=start_time,
        end_time=end_time,
        timezone_label=timezone_label,
    )
    return await enqueue_email(
        database,
        event_key=f"booking-cancellation:{booking['booking_id']}",
        recipient=_email_recipient(student),
        category="booking_cancellation",
        content=content,
        settings=settings,
        session=session,
    )
