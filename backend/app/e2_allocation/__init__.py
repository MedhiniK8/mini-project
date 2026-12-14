"""Time interval allocation and calendar presentation rules."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from enum import StrEnum
from zoneinfo import ZoneInfo

from app.contracts.booking import TimeInterval, intervals_overlap


class CalendarStatus(StrEnum):
    FREE = "FREE"
    BOOKED = "BOOKED"
    MY_BOOKING = "MY_BOOKING"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class CalendarEntry:
    start: datetime
    end: datetime
    status: CalendarStatus

    @property
    def interval(self) -> TimeInterval:
        return TimeInterval(start=self.start, end=self.end)


@dataclass(frozen=True)
class Reservation:
    interval: TimeInterval
    owner_id: str | None = None
    blocked: bool = False


@dataclass(frozen=True)
class EquipmentAvailability:
    equipment_id: str
    requested: int
    available: int

    @property
    def is_available(self) -> bool:
        return self.requested <= self.available


def build_day_calendar(
    day: date,
    operating_start: time,
    operating_end: time,
    timezone_name: str,
    reservations: list[Reservation],
    viewer_id: str | None = None,
) -> list[CalendarEntry]:
    """Partition operating hours into continuous, non-overlapping states."""
    if operating_start >= operating_end:
        raise ValueError("Overnight operating hours are not supported.")
    zone = ZoneInfo(timezone_name)
    window_start = datetime.combine(day, operating_start, zone).astimezone(timezone.utc)
    window_end = datetime.combine(day, operating_end, zone).astimezone(timezone.utc)
    window = TimeInterval(start=window_start, end=window_end)

    relevant: list[tuple[TimeInterval, CalendarStatus]] = []
    for reservation in reservations:
        if not intervals_overlap(window, reservation.interval):
            continue
        start = max(window.start, reservation.interval.start)
        end = min(window.end, reservation.interval.end)
        status = (
            CalendarStatus.BLOCKED
            if reservation.blocked
            else CalendarStatus.MY_BOOKING
            if viewer_id is not None and reservation.owner_id == viewer_id
            else CalendarStatus.BOOKED
        )
        relevant.append((TimeInterval(start=start, end=end), status))

    relevant.sort(key=lambda item: item[0].start)
    for previous, current in zip(relevant, relevant[1:]):
        if intervals_overlap(previous[0], current[0]):
            raise ValueError("Authoritative reservations overlap.")

    entries: list[CalendarEntry] = []
    cursor = window.start
    for interval, status in relevant:
        if cursor < interval.start:
            entries.append(CalendarEntry(cursor, interval.start, CalendarStatus.FREE))
        entries.append(CalendarEntry(interval.start, interval.end, status))
        cursor = interval.end
    if cursor < window.end:
        entries.append(CalendarEntry(cursor, window.end, CalendarStatus.FREE))
    return merge_adjacent(entries)


def build_seven_day_calendar(
    start_day: date,
    operating_start: time,
    operating_end: time,
    timezone_name: str,
    reservations_by_day: dict[date, list[Reservation]],
    viewer_id: str | None = None,
) -> dict[date, list[CalendarEntry]]:
    """Build today's calendar and the next six local dates."""
    return {
        start_day + timedelta(days=offset): build_day_calendar(
            start_day + timedelta(days=offset),
            operating_start,
            operating_end,
            timezone_name,
            reservations_by_day.get(start_day + timedelta(days=offset), []),
            viewer_id,
        )
        for offset in range(7)
    }


def validate_selected_free_interval(
    requested: TimeInterval,
    selected: CalendarEntry,
    now: datetime | None = None,
) -> None:
    if selected.status is not CalendarStatus.FREE:
        raise ValueError("The selected interval is no longer free.")
    if requested.start < selected.start or requested.end > selected.end:
        raise ValueError("Booking times must be contained in the selected free interval.")
    current = now or datetime.now(timezone.utc)
    if requested.start < current.astimezone(timezone.utc):
        raise ValueError("Bookings cannot be made in the past.")


def validate_player_count(player_count: int, minimum: int, maximum: int) -> None:
    if (
        type(player_count) is not int
        or type(minimum) is not int
        or type(maximum) is not int
        or minimum < 1
        or maximum < minimum
    ):
        raise ValueError("Sport player limits are not configured correctly.")
    if not minimum <= player_count <= maximum:
        raise ValueError(f"Player count must be between {minimum} and {maximum}.")


def preview_equipment(
    requested: dict[str, int],
    available_by_equipment: dict[str, int],
) -> list[EquipmentAvailability]:
    if any(quantity <= 0 for quantity in requested.values()):
        raise ValueError("Equipment quantities must be positive.")
    return [
        EquipmentAvailability(
            equipment_id=equipment_id,
            requested=quantity,
            available=max(0, available_by_equipment.get(equipment_id, 0)),
        )
        for equipment_id, quantity in requested.items()
    ]


def split_interval(
    free_interval: CalendarEntry,
    booked_interval: TimeInterval,
    booked_status: CalendarStatus = CalendarStatus.BOOKED,
) -> list[CalendarEntry]:
    if free_interval.status is not CalendarStatus.FREE:
        raise ValueError("Only a free interval can be split.")
    if booked_interval.start < free_interval.start or booked_interval.end > free_interval.end:
        raise ValueError("The booking must be contained within the free interval.")
    result: list[CalendarEntry] = []
    if free_interval.start < booked_interval.start:
        result.append(CalendarEntry(free_interval.start, booked_interval.start, CalendarStatus.FREE))
    result.append(CalendarEntry(booked_interval.start, booked_interval.end, booked_status))
    if booked_interval.end < free_interval.end:
        result.append(CalendarEntry(booked_interval.end, free_interval.end, CalendarStatus.FREE))
    return result


def merge_adjacent(entries: list[CalendarEntry]) -> list[CalendarEntry]:
    merged: list[CalendarEntry] = []
    for entry in sorted(entries, key=lambda item: item.start):
        if entry.start >= entry.end:
            continue
        if (
            merged
            and merged[-1].end == entry.start
            and merged[-1].status is entry.status
        ):
            previous = merged[-1]
            merged[-1] = CalendarEntry(previous.start, entry.end, previous.status)
        else:
            if merged and merged[-1].end > entry.start:
                raise ValueError("Calendar intervals overlap.")
            merged.append(entry)
    return merged
