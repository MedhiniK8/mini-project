from datetime import datetime, time, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.e3_persistence.mongo import get_database
from app.e4_communication import admin_module_routes
from app.e4_communication.admin_routes import require_admin
from app.main import create_app


class EmptyCursor:
    def sort(self, *_args, **_kwargs):
        return self

    async def to_list(self, *, length: int):
        return []


class BookingCollection:
    def __init__(self) -> None:
        self.query = None

    def find(self, query):
        self.query = query
        return EmptyCursor()


class BookingDatabase:
    def __init__(self) -> None:
        self.bookings = BookingCollection()

    def __getitem__(self, name):
        if name == "bookings":
            return self.bookings
        raise AssertionError(f"Unexpected collection access: {name}")


def _client(database):
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin="http://localhost:5173",
    )
    application = create_app(settings)

    async def provide_database():
        return database

    async def provide_admin():
        return {}, {"_id": "admin"}

    application.dependency_overrides[get_database] = provide_database
    application.dependency_overrides[require_admin] = provide_admin
    return TestClient(application)


def test_admin_court_creation_passes_hours_timezone_capacity_and_initial_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    async def create_court(
        _database,
        court_id,
        sport_id,
        court_number,
        court_name,
        capacity,
        timezone_name,
        weekly_hours,
        active,
    ):
        captured.update(
            court_id=court_id,
            sport_id=sport_id,
            court_number=court_number,
            court_name=court_name,
            capacity=capacity,
            timezone=timezone_name,
            hours=weekly_hours,
            active=active,
        )
        return {"court_id": court_id, "court_name": court_name, "active": active}

    monkeypatch.setattr(
        admin_module_routes,
        "add_court_with_operating_hours",
        create_court,
    )
    sport_id = str(uuid4())
    with _client(object()) as client:
        response = client.post(
            "/api/admin/courts",
            json={
                "sport_id": sport_id,
                "court_number": "A1",
                "court_name": "North Court",
                "capacity": 12,
                "timezone": "Asia/Kolkata",
                "active": False,
                "operating_hours": [
                    {"weekday": 0, "opens_at": "08:00", "closes_at": "20:00"}
                ],
            },
        )

    assert response.status_code == 201
    assert response.json()["active"] is False
    assert captured["sport_id"] == sport_id
    assert captured["court_name"] == "North Court"
    assert captured["capacity"] == 12
    assert captured["timezone"] == "Asia/Kolkata"
    assert captured["active"] is False
    assert captured["hours"] == [
        {"weekday": 0, "opens_at": "08:00", "closes_at": "20:00"}
    ]


def test_admin_bookings_filter_by_asia_kolkata_date_and_query_parameters() -> None:
    database = BookingDatabase()
    booking_date = (datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=2))
    expected_start = datetime.combine(
        booking_date, time.min, ZoneInfo("Asia/Kolkata")
    ).astimezone(timezone.utc)
    expected_end = (
        datetime.combine(booking_date, time.min, ZoneInfo("Asia/Kolkata"))
        + timedelta(days=1)
    ).astimezone(timezone.utc)
    sport_id = str(uuid4())
    court_id = str(uuid4())

    with _client(database) as client:
        response = client.get(
            "/api/admin/bookings",
            params={
                "date": booking_date.isoformat(),
                "sport_id": sport_id,
                "court_id": court_id,
                "status": "cancelled",
            },
        )

    assert response.status_code == 200
    assert response.json() == []
    assert database.bookings.query == {
        "start": {"$gte": expected_start, "$lt": expected_end},
        "sport_id": sport_id,
        "court_id": court_id,
        "status": "cancelled",
    }


def test_admin_bookings_uses_seven_asia_kolkata_calendar_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    zone = ZoneInfo("Asia/Kolkata")
    fixed_now = datetime(2026, 12, 17, 16, 19, 22, tzinfo=zone)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_now.astimezone(tz) if tz else fixed_now.replace(tzinfo=None)

    monkeypatch.setattr(admin_module_routes, "datetime", FrozenDatetime)
    database = BookingDatabase()
    sport_id = str(uuid4())
    court_id = str(uuid4())

    with _client(database) as client:
        response = client.get(
            "/api/admin/bookings",
            params={
                "sport_id": sport_id,
                "court_id": court_id,
                "status": "confirmed",
            },
        )

    assert response.status_code == 200
    assert database.bookings.query == {
        "start": {
            "$gte": datetime(2026, 12, 16, 18, 30, tzinfo=timezone.utc),
            "$lt": datetime(2026, 12, 23, 18, 30, tzinfo=timezone.utc),
        },
        "sport_id": sport_id,
        "court_id": court_id,
        "status": "confirmed",
    }


def test_admin_bookings_reject_unknown_status_filter() -> None:
    database = BookingDatabase()
    with _client(database) as client:
        response = client.get("/api/admin/bookings", params={"status": "pending"})

    assert response.status_code == 422
    assert database.bookings.query is None


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("2030-04-03T09:00:00+00:00", "2030-04-03T09:00:00+00:00"),
        ("2030-04-03T10:00:00+00:00", "2030-04-03T09:00:00+00:00"),
    ],
)
def test_admin_blockout_route_rejects_non_increasing_intervals(start: str, end: str) -> None:
    with _client(object()) as client:
        response = client.post(
            "/api/admin/blockouts",
            json={
                "sport_id": str(uuid4()),
                "court_id": str(uuid4()),
                "start": start,
                "end": end,
                "reason": "Maintenance",
            },
        )

    assert response.status_code == 422
