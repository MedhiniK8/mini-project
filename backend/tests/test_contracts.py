"""Validation tests for shared request and engine contracts."""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.contracts.booking import BookingRequest, EquipmentRequest, TimeInterval


def test_booking_request_accepts_valid_interval_and_empty_equipment() -> None:
    start = datetime(2026, 12, 1, 10, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    request = BookingRequest(
        court_id=uuid4(),
        interval={"start": start, "end": start + timedelta(hours=1)},
        player_count=2,
    )

    assert request.equipment == []
    assert request.interval.start.tzinfo == timezone.utc
    assert request.interval.start.hour == 4
    assert not hasattr(request, "user_id")


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 11)),
        (
            datetime(2026, 12, 1, 11, tzinfo=timezone.utc),
            datetime(2026, 12, 1, 10, tzinfo=timezone.utc),
        ),
        (
            datetime(2026, 12, 1, 10, tzinfo=timezone.utc),
            datetime(2026, 12, 1, 10, tzinfo=timezone.utc),
        ),
    ],
)
def test_invalid_interval_is_rejected(start: datetime, end: datetime) -> None:
    with pytest.raises(ValidationError):
        TimeInterval(start=start, end=end)


@pytest.mark.parametrize("quantity", [0, -1])
def test_equipment_quantity_must_be_positive(quantity: int) -> None:
    with pytest.raises(ValidationError):
        EquipmentRequest(equipment_id=uuid4(), quantity=quantity)


@pytest.mark.parametrize("player_count", [0, -2])
def test_player_count_must_be_positive(player_count: int) -> None:
    now = datetime.now(timezone.utc)
    with pytest.raises(ValidationError):
        BookingRequest(
            court_id=uuid4(),
            interval={"start": now, "end": now + timedelta(hours=1)},
            player_count=player_count,
        )


def test_booking_request_rejects_client_supplied_owner() -> None:
    now = datetime.now(timezone.utc)
    with pytest.raises(ValidationError):
        BookingRequest(
            court_id=uuid4(),
            interval={"start": now, "end": now + timedelta(hours=1)},
            player_count=1,
            user_id="STUDENT-001",
        )
