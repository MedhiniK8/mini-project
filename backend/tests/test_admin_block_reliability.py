from datetime import datetime, time, timedelta, timezone
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.contracts.booking import TimeInterval
from app.e2_allocation import CalendarStatus, Reservation, build_day_calendar
from app.e3_persistence.facility import (
    FacilityConfigurationConflict,
    add_admin_block,
)
from app.e3_persistence.mongo import get_database
from app.e4_communication.auth_routes import optional_student
from app.main import create_app


class FakeSession:
    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def with_transaction(self, callback: Any) -> None:
        await callback(self)


class FakeClient:
    def start_session(self) -> FakeSession:
        return FakeSession()


class FacilityCollection:
    def __init__(self, documents: list[dict[str, Any]] | None = None) -> None:
        self.documents = documents or []
        self.inserted: list[dict[str, Any]] = []

    async def update_one(self, *_: Any, **__: Any) -> Any:
        return type("UpdateResult", (), {"matched_count": 1})()

    async def find_one(
        self,
        query: dict[str, Any],
        *_: Any,
        **__: Any,
    ) -> dict[str, Any] | None:
        start_before = query.get("start", {}).get("$lt")
        end_after = query.get("end", {}).get("$gt")
        status_filter = query.get("status")
        for document in self.documents:
            status_matches = (
                document.get("status", "active") != status_filter["$ne"]
                if isinstance(status_filter, dict) and "$ne" in status_filter
                else status_filter is None or document.get("status") == status_filter
            )
            if (
                document.get("court_id") == query.get("court_id")
                and (start_before is None or document["start"] < start_before)
                and (end_after is None or document["end"] > end_after)
                and status_matches
            ):
                return document
        return None

    async def insert_one(self, document: dict[str, Any], **_: Any) -> None:
        self.inserted.append(document)


class FacilityDatabase:
    def __init__(
        self,
        *,
        bookings: list[dict[str, Any]] | None = None,
        blocks: list[dict[str, Any]] | None = None,
    ) -> None:
        self.client = FakeClient()
        self.collections = {
            "courts": FacilityCollection(),
            "bookings": FacilityCollection(bookings),
            "admin_blocks": FacilityCollection(blocks),
            "calendar_outbox": FacilityCollection(),
        }

    def __getitem__(self, name: str) -> FacilityCollection:
        return self.collections[name]


@pytest.mark.asyncio
async def test_admin_blocks_reject_overlap_but_allow_adjacent_intervals() -> None:
    court_id = str(uuid4())
    start = datetime(2030, 1, 1, 8, tzinfo=timezone.utc)
    existing = {"court_id": court_id, "start": start, "end": start + timedelta(hours=1)}
    database = FacilityDatabase(blocks=[existing])

    with pytest.raises(FacilityConfigurationConflict, match="another administrative block"):
        await add_admin_block(
            database,
            court_id,
            TimeInterval(start=start + timedelta(minutes=30), end=start + timedelta(hours=2)),
        )
    assert database["admin_blocks"].inserted == []

    adjacent_id = await add_admin_block(
        database,
        court_id,
        TimeInterval(start=start + timedelta(hours=1), end=start + timedelta(hours=2)),
    )
    assert adjacent_id
    assert len(database["admin_blocks"].inserted) == 1


@pytest.mark.asyncio
async def test_cancelled_admin_block_does_not_prevent_a_new_block() -> None:
    court_id = str(uuid4())
    start = datetime(2030, 1, 1, 8, tzinfo=timezone.utc)
    cancelled = {
        "court_id": court_id,
        "start": start,
        "end": start + timedelta(hours=1),
        "status": "cancelled",
    }
    database = FacilityDatabase(blocks=[cancelled])

    block_id = await add_admin_block(
        database,
        court_id,
        TimeInterval(start=start + timedelta(minutes=30), end=start + timedelta(hours=2)),
    )

    assert block_id
    assert len(database["admin_blocks"].inserted) == 1


@pytest.mark.asyncio
async def test_admin_block_still_rejects_an_overlapping_confirmed_booking() -> None:
    court_id = str(uuid4())
    start = datetime(2030, 1, 1, 8, tzinfo=timezone.utc)
    database = FacilityDatabase(
        bookings=[
            {
                "court_id": court_id,
                "status": "confirmed",
                "start": start,
                "end": start + timedelta(hours=1),
            }
        ]
    )

    with pytest.raises(FacilityConfigurationConflict, match="current or future booking"):
        await add_admin_block(
            database,
            court_id,
            TimeInterval(start=start, end=start + timedelta(minutes=30)),
        )
    assert database["admin_blocks"].inserted == []


def test_adjacent_administrative_blocks_remain_one_continuous_blocked_interval() -> None:
    day = datetime(2030, 1, 1).date()
    first = TimeInterval(
        start=datetime(2030, 1, 1, 8, tzinfo=timezone.utc),
        end=datetime(2030, 1, 1, 9, tzinfo=timezone.utc),
    )
    second = TimeInterval(
        start=datetime(2030, 1, 1, 9, tzinfo=timezone.utc),
        end=datetime(2030, 1, 1, 10, tzinfo=timezone.utc),
    )

    intervals = build_day_calendar(
        day,
        time(6),
        time(20),
        "UTC",
        [Reservation(first, blocked=True), Reservation(second, blocked=True)],
        None,
    )

    blocked = [item for item in intervals if item.status is CalendarStatus.BLOCKED]
    assert len(blocked) == 1
    assert (blocked[0].start.hour, blocked[0].end.hour) == (8, 10)


class CalendarCursor:
    def __init__(self, documents: list[dict[str, Any]]) -> None:
        self.documents = documents

    async def to_list(self) -> list[dict[str, Any]]:
        return self.documents


class CalendarCollection:
    def __init__(self, name: str, court_id: str, blocks: list[dict[str, Any]]) -> None:
        self.name = name
        self.court_id = court_id
        self.blocks = blocks

    async def find_one(self, query: dict[str, Any], *_: Any, **__: Any) -> dict[str, Any] | None:
        if self.name == "courts":
            return {
                "court_id": self.court_id,
                "sport_id": str(uuid4()),
                "active": True,
                "timezone": "Asia/Kolkata",
            }
        if self.name == "court_operating_hours":
            return {"opens_at": "06:00", "closes_at": "20:00"}
        return None

    def find(self, query: dict[str, Any]) -> CalendarCursor:
        return CalendarCursor(self.blocks if self.name == "admin_blocks" else [])


class InvalidCalendarDatabase:
    def __init__(self, court_id: str) -> None:
        start = datetime.now(ZoneInfo("Asia/Kolkata")).replace(
            hour=8, minute=0, second=0, microsecond=0
        ).astimezone(timezone.utc)
        self.collections = {
            name: CalendarCollection(
                name,
                court_id,
                [
                    {"start": start, "end": start + timedelta(hours=1)},
                    {
                        "start": start + timedelta(minutes=30),
                        "end": start + timedelta(hours=2),
                    },
                ],
            )
            for name in ("courts", "court_operating_hours", "bookings", "admin_blocks")
        }

    def __getitem__(self, name: str) -> CalendarCollection:
        return self.collections[name]


def test_calendar_overlap_in_persisted_blocks_returns_structured_error() -> None:
    court_id = str(uuid4())
    database = InvalidCalendarDatabase(court_id)
    settings = Settings(_env_file=None, mongodb_uri=None, frontend_origin="http://localhost:5173")
    application = create_app(settings)

    async def provide_database():
        return database

    async def provide_anonymous_viewer():
        return None

    application.dependency_overrides[get_database] = provide_database
    application.dependency_overrides[optional_student] = provide_anonymous_viewer

    with TestClient(application) as client:
        response = client.get(f"/api/courts/{court_id}/calendar")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "calendar_data_invalid"
