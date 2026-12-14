"""Persistence invariant tests that do not require a live MongoDB deployment."""

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.contracts.booking import BookingRequest
from app.e3_persistence.bookings import (
    BookingSetupIncomplete,
    _check_booking_configuration,
    _minute_claims,
)


def test_one_hour_interval_generates_exactly_sixty_utc_minute_claims() -> None:
    start = datetime(2030, 1, 1, 3, 30, tzinfo=timezone.utc)
    claims = _minute_claims(start, start + timedelta(hours=1), "Asia/Kolkata")

    assert len(claims) == 60
    assert claims[0] == {"slot_date": "2030-01-01", "minute_index": 210}
    assert claims[-1] == {"slot_date": "2030-01-01", "minute_index": 269}


def test_minute_claim_generation_rejects_partial_minutes_and_local_midnight() -> None:
    start = datetime(2030, 1, 1, 3, 30, 30, tzinfo=timezone.utc)
    with pytest.raises(BookingSetupIncomplete, match="whole-minute"):
        _minute_claims(start, start + timedelta(hours=1), "Asia/Kolkata")

    start = datetime(2030, 1, 1, 18, 0, tzinfo=timezone.utc)
    with pytest.raises(BookingSetupIncomplete, match="midnight"):
        _minute_claims(start, start + timedelta(hours=1), "Asia/Kolkata")


def test_booking_request_rejects_duplicate_equipment_ids() -> None:
    now = datetime.now(timezone.utc) + timedelta(days=1)
    equipment_id = uuid4()
    with pytest.raises(ValidationError, match="only be requested once"):
        BookingRequest(
            court_id=uuid4(),
            interval={"start": now, "end": now + timedelta(hours=1)},
            player_count=2,
            equipment=[
                {"equipment_id": equipment_id, "quantity": 1},
                {"equipment_id": equipment_id, "quantity": 2},
            ],
        )


@pytest.mark.parametrize(
    ("player_count", "error"),
    [
        (2, None),
        (1, "sport's configured limits"),
        (9, "sport's configured limits"),
        (5, "configured limits"),
    ],
)
def test_booking_configuration_enforces_sport_and_court_bounds(
    player_count: int,
    error: str | None,
) -> None:
    court_id = str(uuid4())
    sport_id = str(uuid4())
    court = {
        "court_id": court_id,
        "sport_id": sport_id,
        "active": True,
        "capacity": 4,
        "timezone": "UTC",
    }
    sport = {
        "sport_id": sport_id,
        "active": True,
        "min_players": 2,
        "max_players": 8,
    }
    start = datetime.now(timezone.utc).replace(second=0, microsecond=0) + timedelta(days=1)
    start = start.replace(hour=9, minute=0)

    class Collection:
        def __init__(self, document=None) -> None:
            self.document = document
            self.find_calls = 0

        async def find_one(self, query, session=None):
            if self.document is None:
                return None
            for key, value in query.items():
                if key.startswith("$"):
                    continue
                if key in self.document and self.document[key] != value:
                    return None
            return self.document

        def find(self, query, session=None):
            self.find_calls += 1
            return self

        async def to_list(self, length=None):
            if length == 0:
                raise ValueError("to_list() length must be greater than 0")
            return []

    class Database:
        def __init__(self) -> None:
            self.collections = {
                "courts": Collection(court),
                "sports": Collection(sport),
                "admin_blocks": Collection(),
                "court_operating_hours": Collection(
                    {
                        "court_id": court_id,
                        "weekday": start.weekday(),
                        "opens_at": "00:00",
                        "closes_at": "23:59",
                    }
                ),
                "equipment_items": Collection(),
            }

        def __getitem__(self, name):
            return self.collections[name]

    database = Database()
    request = BookingRequest(
        court_id=court_id,
        interval={"start": start, "end": start + timedelta(hours=1)},
        player_count=player_count,
    )

    if error is not None:
        with pytest.raises(BookingSetupIncomplete, match=error):
            asyncio.run(_check_booking_configuration(database, request))
    else:
        result = asyncio.run(_check_booking_configuration(database, request))
        assert result[2] == []
        assert database["equipment_items"].find_calls == 0
