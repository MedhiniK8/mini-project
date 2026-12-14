"""Calendar and interval invariants for the E2 allocation engine."""

from datetime import date, datetime, time, timedelta, timezone

import pytest

from app.contracts.booking import TimeInterval
from app.e2_allocation import (
    CalendarEntry,
    CalendarStatus,
    Reservation,
    build_day_calendar,
    build_seven_day_calendar,
    merge_adjacent,
    preview_equipment,
    split_interval,
    validate_player_count,
    validate_selected_free_interval,
)


def utc_interval(hour: int, end_hour: int) -> TimeInterval:
    base = datetime(2030, 1, 1, tzinfo=timezone.utc)
    return TimeInterval(
        start=base + timedelta(hours=hour),
        end=base + timedelta(hours=end_hour),
    )


def test_calendar_splits_booking_and_presents_owner_teal_only_to_owner() -> None:
    reservations = [Reservation(utc_interval(8, 10), owner_id="student-1")]

    public = build_day_calendar(
        date(2030, 1, 1), time(6), time(20), "UTC", reservations
    )
    mine = build_day_calendar(
        date(2030, 1, 1), time(6), time(20), "UTC", reservations, "student-1"
    )

    assert [(item.start.hour, item.end.hour, item.status) for item in public] == [
        (6, 8, CalendarStatus.FREE),
        (8, 10, CalendarStatus.BOOKED),
        (10, 20, CalendarStatus.FREE),
    ]
    assert mine[1].status is CalendarStatus.MY_BOOKING


def test_calendar_marks_admin_blocks_grey_and_builds_exactly_seven_days() -> None:
    start_day = date(2030, 1, 1)
    blocked = Reservation(utc_interval(8, 9), blocked=True)
    calendar = build_seven_day_calendar(
        start_day,
        time(6),
        time(20),
        "UTC",
        {start_day: [blocked]},
    )

    assert len(calendar) == 7
    assert calendar[start_day][1].status is CalendarStatus.BLOCKED
    assert calendar[start_day + timedelta(days=1)] == [
        CalendarEntry(
            datetime(2030, 1, 2, 6, tzinfo=timezone.utc),
            datetime(2030, 1, 2, 20, tzinfo=timezone.utc),
            CalendarStatus.FREE,
        )
    ]


def test_split_and_merge_preserve_continuous_half_open_intervals() -> None:
    free = CalendarEntry(
        datetime(2030, 1, 1, 6, tzinfo=timezone.utc),
        datetime(2030, 1, 1, 20, tzinfo=timezone.utc),
        CalendarStatus.FREE,
    )
    pieces = split_interval(free, utc_interval(8, 10))

    assert len(pieces) == 3
    assert pieces[0].end == pieces[1].start
    assert pieces[1].end == pieces[2].start
    restored = CalendarEntry(pieces[0].end, pieces[2].start, CalendarStatus.FREE)
    assert merge_adjacent([pieces[0], restored, pieces[2]]) == [
        CalendarEntry(free.start, free.end, CalendarStatus.FREE)
    ]


def test_validation_rejects_out_of_range_times_players_and_equipment_shortage() -> None:
    selected = CalendarEntry(
        datetime(2030, 1, 1, 6, tzinfo=timezone.utc),
        datetime(2030, 1, 1, 20, tzinfo=timezone.utc),
        CalendarStatus.FREE,
    )
    with pytest.raises(ValueError, match="contained"):
        validate_selected_free_interval(utc_interval(5, 6), selected)
    with pytest.raises(ValueError, match="between"):
        validate_player_count(11, 1, 10)
    with pytest.raises(ValueError, match="between"):
        validate_player_count(1, 2, 4)
    with pytest.raises(ValueError, match="between"):
        validate_player_count(5, 2, 4)
    with pytest.raises(ValueError, match="past"):
        validate_selected_free_interval(
            utc_interval(8, 9), selected, now=datetime(2030, 1, 1, 9, tzinfo=timezone.utc)
        )

    preview = preview_equipment({"racket": 2}, {"racket": 1})
    assert preview[0].is_available is False


def test_calendar_rejects_overlaps_and_overnight_configuration() -> None:
    with pytest.raises(ValueError, match="overlap"):
        build_day_calendar(
            date(2030, 1, 1),
            time(6),
            time(20),
            "UTC",
            [Reservation(utc_interval(8, 10)), Reservation(utc_interval(9, 11))],
        )
    with pytest.raises(ValueError, match="Overnight"):
        build_day_calendar(date(2030, 1, 1), time(20), time(6), "UTC", [])
