from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.contracts.booking import BookingRequest
from app.e3_persistence import bookings as booking_persistence
from app.e3_persistence.bookings import (
    CancellationNotAllowed,
    cancel_booking,
    create_booking,
)

COURT_ID = str(uuid4())


class FakeSession:
    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def with_transaction(self, callback: Any) -> Any:
        return await callback(self)


class FakeClient:
    def start_session(self) -> FakeSession:
        return FakeSession()


class FakeDatabase:
    def __init__(self) -> None:
        self.client = FakeClient()
        self.collections: dict[str, Any] = {}

    def __getitem__(self, name: str) -> Any:
        return self.collections[name]


def _booking_request() -> BookingRequest:
    start = (datetime.now(timezone.utc) + timedelta(days=3)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    return BookingRequest.model_validate(
        {
            "court_id": COURT_ID,
            "interval": {
                "start": start.isoformat(),
                "end": (start + timedelta(minutes=30)).isoformat(),
            },
            "player_count": 2,
        }
    )


def _student() -> dict[str, str]:
    return {"full_name": "CourtSide Student", "email": "student@example.com"}


def _booking_database(events: list[str] | None = None) -> FakeDatabase:
    database = FakeDatabase()
    database.collections = {
        "bookings": SimpleNamespace(
            find_one=None,
            insert_one=None,
            update_one=None,
        ),
        "slot_claims": SimpleNamespace(insert_many=None, delete_many=None),
        "equipment_allocations": SimpleNamespace(delete_many=None),
        "courts": SimpleNamespace(find_one=None, update_one=None),
        "sports": SimpleNamespace(find_one=None),
        "equipment_items": SimpleNamespace(update_one=None),
    }
    if events is not None:
        async def insert_booking(*_args: Any, **_kwargs: Any) -> None:
            events.append("booking")

        database["bookings"].insert_one = insert_booking
    return database


@pytest.mark.asyncio
async def test_successful_booking_queues_confirmation_after_persisting(monkeypatch) -> None:
    events: list[str] = []
    database = _booking_database(events)
    database["bookings"].find_one = _return_none()
    database["slot_claims"].insert_many = _async_noop()
    court = {"court_id": COURT_ID, "sport_id": "sport-1", "timezone": "UTC"}
    sport = {"sport_id": "sport-1", "name": "Basketball"}

    async def check_configuration(*_args: Any, **_kwargs: Any):
        return court, sport, []

    async def enqueue_confirmation(*_args: Any, **_kwargs: Any) -> bool:
        events.append("confirmation")
        return True

    async def enqueue_calendar(*_args: Any, **_kwargs: Any) -> None:
        events.append("calendar")

    monkeypatch.setattr(
        booking_persistence, "_check_booking_configuration", check_configuration
    )
    monkeypatch.setattr(booking_persistence, "_bump_booking_revisions", _async_noop())
    monkeypatch.setattr(
        booking_persistence, "enqueue_booking_confirmation_email", enqueue_confirmation
    )
    monkeypatch.setattr(booking_persistence, "enqueue_calendar_event", enqueue_calendar)

    booking = await create_booking(
        database,
        _booking_request(),
        "student-1",
        "create-booking-1",
        student=_student(),
        settings=Settings(_env_file=None),
    )

    assert booking["status"] == "confirmed"
    assert events.index("booking") < events.index("confirmation")
    assert events.count("confirmation") == 1


@pytest.mark.asyncio
async def test_conflicting_booking_does_not_queue_confirmation(monkeypatch) -> None:
    database = _booking_database()
    database["bookings"].find_one = _return_none()

    async def conflict(*_args: Any, **_kwargs: Any) -> None:
        raise DuplicateKeyError("overlapping court slot")

    database["slot_claims"].insert_many = conflict
    confirmation_calls: list[bool] = []

    async def check_configuration(*_args: Any, **_kwargs: Any):
        return (
            {"court_id": COURT_ID, "sport_id": "sport-1", "timezone": "UTC"},
            {"sport_id": "sport-1", "name": "Basketball"},
            [],
        )

    async def enqueue_confirmation(*_args: Any, **_kwargs: Any) -> bool:
        confirmation_calls.append(True)
        return True

    monkeypatch.setattr(
        booking_persistence, "_check_booking_configuration", check_configuration
    )
    monkeypatch.setattr(booking_persistence, "_bump_booking_revisions", _async_noop())
    monkeypatch.setattr(
        booking_persistence, "enqueue_booking_confirmation_email", enqueue_confirmation
    )

    with pytest.raises(DuplicateKeyError):
        await create_booking(
            database,
            _booking_request(),
            "student-1",
            "conflicting-booking",
            student=_student(),
            settings=Settings(_env_file=None),
        )

    assert confirmation_calls == []


@pytest.mark.asyncio
async def test_repeated_cancellation_queues_only_one_notification(monkeypatch) -> None:
    database = _booking_database()
    booking = {
        "booking_id": str(uuid4()),
        "reference": "SB-1234ABCD",
        "user_id": "student-1",
        "sport_id": "sport-1",
        "court_id": "court-1",
        "start": datetime.now(timezone.utc) + timedelta(days=3),
        "end": datetime.now(timezone.utc) + timedelta(days=3, minutes=30),
        "equipment": [],
        "status": "confirmed",
    }
    results = [deepcopy(booking), {**deepcopy(booking), "status": "cancelled"}]

    async def find_booking(*_args: Any, **_kwargs: Any):
        return results.pop(0)

    database["bookings"].find_one = find_booking
    database["bookings"].update_one = _matched_update(1)
    database["courts"].find_one = _return_value({"timezone": "UTC"})
    database["courts"].update_one = _async_noop()
    database["sports"].find_one = _return_value({"name": "Basketball"})
    database["slot_claims"].delete_many = _async_noop()
    database["equipment_allocations"].delete_many = _async_noop()
    cancellations: list[str] = []

    async def enqueue_cancellation(
        _database: Any, *, booking: dict[str, Any], **_kwargs: Any
    ) -> bool:
        cancellations.append(booking["booking_id"])
        return True

    monkeypatch.setattr(
        booking_persistence,
        "enqueue_booking_cancellation_email",
        enqueue_cancellation,
    )
    monkeypatch.setattr(booking_persistence, "enqueue_calendar_event", _async_noop())

    first = await cancel_booking(
        database,
        booking["booking_id"],
        "student-1",
        student=_student(),
        settings=Settings(_env_file=None),
    )
    second = await cancel_booking(
        database,
        booking["booking_id"],
        "student-1",
        student=_student(),
        settings=Settings(_env_file=None),
    )

    assert first["status"] == second["status"] == "cancelled"
    assert cancellations == [booking["booking_id"]]


@pytest.mark.asyncio
async def test_failed_cancellation_does_not_queue_notification(monkeypatch) -> None:
    database = _booking_database()
    booking = {
        "booking_id": str(uuid4()),
        "reference": "SB-1234ABCD",
        "user_id": "student-1",
        "sport_id": "sport-1",
        "court_id": "court-1",
        "start": datetime.now(timezone.utc) + timedelta(days=3),
        "end": datetime.now(timezone.utc) + timedelta(days=3, minutes=30),
        "equipment": [],
        "status": "confirmed",
    }
    database["bookings"].find_one = _return_value(booking)
    database["bookings"].update_one = _matched_update(0)
    database["courts"].update_one = _async_noop()
    cancellation_calls: list[bool] = []

    async def enqueue_cancellation(*_args: Any, **_kwargs: Any) -> bool:
        cancellation_calls.append(True)
        return True

    monkeypatch.setattr(
        booking_persistence,
        "enqueue_booking_cancellation_email",
        enqueue_cancellation,
    )

    with pytest.raises(CancellationNotAllowed):
        await cancel_booking(
            database,
            booking["booking_id"],
            "student-1",
            student=_student(),
            settings=Settings(_env_file=None),
        )

    assert cancellation_calls == []


def _async_noop():
    async def noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    return noop


def _return_none():
    async def find_none(*_args: Any, **_kwargs: Any) -> None:
        return None

    return find_none


def _return_value(value: Any):
    async def find_value(*_args: Any, **_kwargs: Any) -> Any:
        return deepcopy(value)

    return find_value


def _matched_update(count: int):
    async def update(*_args: Any, **_kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(matched_count=count)

    return update
