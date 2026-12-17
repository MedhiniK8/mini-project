from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pymongo.errors import BulkWriteError

from app.e4_communication import booking_routes
from app.config import Settings
from app.contracts.booking import BookingRequest
from app.e3_persistence.bookings import BookingBlocked
from app.e3_persistence.mongo import get_database
from app.e4_communication.auth_routes import require_student
from app.main import create_app


class BookingCollection:
    def __init__(self, document: dict[str, Any]) -> None:
        self.document = document

    async def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        if all(self.document.get(key) == value for key, value in query.items()):
            return self.document.copy()
        return None


class BookingDatabase:
    def __init__(self, document: dict[str, Any]) -> None:
        self.bookings = BookingCollection(document)

    def __getitem__(self, name: str) -> BookingCollection:
        assert name == "bookings"
        return self.bookings


def test_idempotent_booking_replay_skips_availability_validation(
    monkeypatch,
) -> None:
    user_id = "01fe26bcs001"
    idempotency_key = "stable-idempotency-key"
    court_id = str(uuid4())
    sport_id = str(uuid4())
    start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    payload = {
        "court_id": court_id,
        "interval": {"start": start.isoformat(), "end": (start + timedelta(hours=1)).isoformat()},
        "player_count": 2,
    }
    request = BookingRequest.model_validate(payload)
    booking = {
        "booking_id": str(uuid4()),
        "reference": "SB-0123456789",
        "user_id": user_id,
        "sport_id": sport_id,
        "court_id": court_id,
        "start": request.interval.start,
        "end": request.interval.end,
        "player_count": request.player_count,
        "equipment": [],
        "status": "confirmed",
        "idempotency_key": idempotency_key,
        "request_fingerprint": booking_routes.request_fingerprint(request),
    }
    database = BookingDatabase(booking)
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin="http://localhost:5173",
    )
    application = create_app(settings)

    async def provide_database():
        return database

    async def provide_student():
        return {}, {"usn": user_id}

    async def unexpected_validation(*args, **kwargs):
        raise AssertionError("An existing idempotent request must bypass availability validation.")

    async def return_existing(*args, **kwargs):
        return booking

    application.dependency_overrides[get_database] = provide_database
    application.dependency_overrides[require_student] = provide_student
    monkeypatch.setattr(booking_routes, "_validate_selection", unexpected_validation)
    monkeypatch.setattr(booking_routes, "create_booking", return_existing)

    with TestClient(application) as client:
        response = client.post(
            "/api/bookings",
            headers={"Idempotency-Key": idempotency_key},
            json=payload,
        )
        conflict = client.post(
            "/api/bookings",
            headers={"Idempotency-Key": idempotency_key},
            json={**payload, "player_count": 3},
        )

    assert response.status_code == 201
    assert response.json()["booking_id"] == booking["booking_id"]
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "idempotency_conflict"


def test_booking_cors_preflight_allows_idempotency_header() -> None:
    origin = "http://localhost:5173"
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin=origin,
    )

    with TestClient(create_app(settings)) as client:
        response = client.options(
            "/api/bookings",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": (
                    "content-type,x-csrf-token,idempotency-key"
                ),
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "Idempotency-Key" in response.headers["access-control-allow-headers"]


def test_bulk_minute_claim_conflict_returns_booking_conflict(monkeypatch) -> None:
    user_id = "01fe26bcs001"
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin="http://localhost:5173",
    )
    application = create_app(settings)
    database = BookingDatabase({"user_id": "another-user", "idempotency_key": "another-key"})

    async def provide_database():
        return database

    async def provide_student():
        return {}, {"usn": user_id}

    async def valid_selection(*args, **kwargs):
        return None

    async def reject_duplicate(*args, **kwargs):
        raise BulkWriteError(
            {
                "writeErrors": [
                    {
                        "code": 11000,
                        "keyPattern": {
                            "court_id": 1,
                            "slot_date": 1,
                            "minute_index": 1,
                        },
                    }
                ]
            }
        )

    application.dependency_overrides[get_database] = provide_database
    application.dependency_overrides[require_student] = provide_student
    monkeypatch.setattr(booking_routes, "_validate_selection", valid_selection)
    monkeypatch.setattr(booking_routes, "create_booking", reject_duplicate)
    start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )

    with TestClient(application) as client:
        response = client.post(
            "/api/bookings",
            headers={"Idempotency-Key": "minute-claim-race-key"},
            json={
                "court_id": str(uuid4()),
                "interval": {
                    "start": start.isoformat(),
                    "end": (start + timedelta(minutes=30)).isoformat(),
                },
                "player_count": 2,
            },
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "booking_conflict"


async def test_admin_blocked_interval_has_a_distinct_selection_error(monkeypatch) -> None:
    start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    request = BookingRequest.model_validate(
        {
            "court_id": str(uuid4()),
            "interval": {
                "start": start.isoformat(),
                "end": (start + timedelta(minutes=30)).isoformat(),
            },
            "player_count": 2,
        }
    )
    court = {
        "court_id": str(request.court_id),
        "sport_id": str(uuid4()),
        "timezone": "UTC",
        "capacity": 10,
    }

    async def get_court(*args, **kwargs):
        return court

    async def get_calendar(*args, **kwargs):
        return {
            "days": [{
                "date": start.date().isoformat(),
                "configured": True,
                "intervals": [{
                    "start": start,
                    "end": start + timedelta(minutes=30),
                    "status": "BLOCKED",
                }],
            }],
        }

    monkeypatch.setattr(booking_routes, "get_court", get_court)
    monkeypatch.setattr(booking_routes, "court_calendar", get_calendar)
    monkeypatch.setattr(booking_routes, "local_today", lambda timezone_name: start.date())

    with pytest.raises(HTTPException) as error:
        await booking_routes._validate_selection({}, request, "01fe26bcs001")

    assert error.value.status_code == 409
    assert error.value.detail == {
        "code": "court_blocked",
        "message": "This interval is blocked by facility administration.",
    }


def test_commit_time_admin_block_has_a_distinct_error(monkeypatch) -> None:
    user_id = "01fe26bcs001"
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin="http://localhost:5173",
    )
    application = create_app(settings)
    database = BookingDatabase({"user_id": "another-user", "idempotency_key": "another-key"})

    async def provide_database():
        return database

    async def provide_student():
        return {}, {"usn": user_id}

    async def valid_selection(*args, **kwargs):
        return None

    async def reject_blocked(*args, **kwargs):
        raise BookingBlocked

    application.dependency_overrides[get_database] = provide_database
    application.dependency_overrides[require_student] = provide_student
    monkeypatch.setattr(booking_routes, "_validate_selection", valid_selection)
    monkeypatch.setattr(booking_routes, "create_booking", reject_blocked)
    start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )

    with TestClient(application) as client:
        response = client.post(
            "/api/bookings",
            headers={"Idempotency-Key": "admin-block-race-key"},
            json={
                "court_id": str(uuid4()),
                "interval": {
                    "start": start.isoformat(),
                    "end": (start + timedelta(minutes=30)).isoformat(),
                },
                "player_count": 2,
            },
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "court_blocked"


def test_bulk_equipment_claim_conflict_returns_equipment_unavailable(monkeypatch) -> None:
    user_id = "01fe26bcs001"
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin="http://localhost:5173",
    )
    application = create_app(settings)
    database = BookingDatabase({"user_id": "another-user", "idempotency_key": "another-key"})

    async def provide_database():
        return database

    async def provide_student():
        return {}, {"usn": user_id}

    async def valid_selection(*args, **kwargs):
        return None

    async def reject_duplicate(*args, **kwargs):
        raise BulkWriteError(
            {
                "writeErrors": [
                    {
                        "code": 11000,
                        "keyPattern": {
                            "equipment_id": 1,
                            "slot_date": 1,
                            "minute_index": 1,
                            "unit_index": 1,
                        },
                    }
                ]
            }
        )

    application.dependency_overrides[get_database] = provide_database
    application.dependency_overrides[require_student] = provide_student
    monkeypatch.setattr(booking_routes, "_validate_selection", valid_selection)
    monkeypatch.setattr(booking_routes, "create_booking", reject_duplicate)
    start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )

    with TestClient(application) as client:
        response = client.post(
            "/api/bookings",
            headers={"Idempotency-Key": "equipment-claim-race-key"},
            json={
                "court_id": str(uuid4()),
                "interval": {
                    "start": start.isoformat(),
                    "end": (start + timedelta(minutes=30)).isoformat(),
                },
                "player_count": 2,
            },
        )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "equipment_unavailable"
