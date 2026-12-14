"""Authentication, validation, and response contracts for facility configuration API."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.e3_persistence.facility import FacilityConfigurationConflict
from app.e3_persistence.mongo import get_database
from app.e4_communication import admin_facility_routes
from app.main import create_app


ADMIN_TOKEN = "test-only-admin-token"
SPORT_ID = str(uuid4())
COURT_ID = str(uuid4())


def _client(token: str | None = ADMIN_TOKEN) -> TestClient:
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        admin_api_token=token,
        frontend_origin="http://localhost:5173",
    )
    application = create_app(settings)

    async def provide_database() -> object:
        return object()

    application.dependency_overrides[get_database] = provide_database
    return TestClient(application)


def test_admin_configuration_routes_require_valid_bearer_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def unexpected_update(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("Unauthorized requests must not reach persistence.")

    monkeypatch.setattr(
        admin_facility_routes,
        "set_sport_player_limits",
        unexpected_update,
    )

    with _client() as client:
        missing = client.put(
            f"/api/admin/facility/sports/{SPORT_ID}/player-limits",
            json={"min_players": 1, "max_players": 20},
        )
        invalid = client.put(
            f"/api/admin/facility/sports/{SPORT_ID}/player-limits",
            headers={"Authorization": "Bearer wrong-token"},
            json={"min_players": 1, "max_players": 20},
        )

    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert ADMIN_TOKEN not in missing.text + invalid.text


def test_admin_configuration_routes_fail_closed_without_configured_token() -> None:
    with _client(token=None) as client:
        response = client.put(
            f"/api/admin/facility/courts/{COURT_ID}/capacity",
            headers={"Authorization": "Bearer supplied-token"},
            json={"capacity": 20},
        )

    assert response.status_code == 503
    assert "ADMIN_API_TOKEN" in response.json()["detail"]


def test_admin_cors_preflight_allows_authorization_header() -> None:
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin="http://localhost:5173",
    )

    with TestClient(create_app(settings)) as client:
        response = client.options(
            f"/api/admin/facility/courts/{COURT_ID}/capacity",
            headers={
                "Origin": settings.frontend_origin,
                "Access-Control-Request-Method": "PUT",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )

    assert response.status_code == 200
    assert "Authorization" in response.headers["access-control-allow-headers"]


def test_sport_limits_update_uses_persistence_and_returns_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int, int]] = []

    async def save_limits(
        _database: object,
        sport_id: str,
        minimum: int,
        maximum: int,
    ) -> None:
        calls.append((sport_id, minimum, maximum))

    monkeypatch.setattr(admin_facility_routes, "set_sport_player_limits", save_limits)

    with _client() as client:
        response = client.put(
            f"/api/admin/facility/sports/{SPORT_ID}/player-limits",
            headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
            json={"min_players": 5, "max_players": 14},
        )

    assert response.status_code == 200
    assert response.json() == {
        "sport_id": SPORT_ID,
        "min_players": 5,
        "max_players": 14,
        "configured": True,
    }
    assert calls == [(SPORT_ID, 5, 14)]


@pytest.mark.parametrize(
    "body",
    [
        {"min_players": 0, "max_players": 4},
        {"min_players": 3, "max_players": 2},
    ],
)
def test_sport_limits_update_rejects_invalid_values(body: dict[str, int]) -> None:
    with _client() as client:
        response = client.put(
            f"/api/admin/facility/sports/{SPORT_ID}/player-limits",
            headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
            json=body,
        )

    assert response.status_code == 422


def test_court_capacity_update_uses_persistence_and_rejects_nonpositive_capacity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int]] = []

    async def save_capacity(_database: object, court_id: str, capacity: int) -> None:
        calls.append((court_id, capacity))

    monkeypatch.setattr(admin_facility_routes, "set_court_capacity", save_capacity)

    with _client() as client:
        valid = client.put(
            f"/api/admin/facility/courts/{COURT_ID}/capacity",
            headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
            json={"capacity": 20},
        )
        invalid = client.put(
            f"/api/admin/facility/courts/{COURT_ID}/capacity",
            headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
            json={"capacity": 0},
        )

    assert valid.status_code == 200
    assert valid.json() == {
        "court_id": COURT_ID,
        "capacity": 20,
        "configured": True,
    }
    assert invalid.status_code == 422
    assert calls == [(COURT_ID, 20)]


def test_court_capacity_conflicts_are_reported_without_hiding_the_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def reject_capacity(
        _database: object,
        _court_id: str,
        _capacity: int,
    ) -> None:
        raise FacilityConfigurationConflict(
            "Court capacity cannot be below the sport's minimum players."
        )

    monkeypatch.setattr(admin_facility_routes, "set_court_capacity", reject_capacity)

    with _client() as client:
        response = client.put(
            f"/api/admin/facility/courts/{COURT_ID}/capacity",
            headers={"Authorization": f"Bearer {ADMIN_TOKEN}"},
            json={"capacity": 1},
        )

    assert response.status_code == 409
    assert "below the sport's minimum" in response.json()["detail"]
