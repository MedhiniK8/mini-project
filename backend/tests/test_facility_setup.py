import pytest
from pydantic import ValidationError
from pymongo import AsyncMongoClient

from app.facility_setup import FacilityConfig
from app.e3_persistence.facility import set_sport_player_limits


def test_facility_configuration_accepts_explicit_operational_values() -> None:
    config = FacilityConfig.model_validate(
        {
            "sport_limits": [
                {"sport": "basketball", "min_players": 2, "max_players": 4}
            ],
            "courts": [
                {
                    "court_id": "11111111-1111-4111-8111-111111111111",
                    "sport": "Basketball",
                    "court_number": "A1",
                    "timezone": "Asia/Kolkata",
                    "active": True,
                    "operating_hours": [
                        {"weekday": 0, "opens_at": "06:00", "closes_at": "20:00"}
                    ],
                }
            ],
            "equipment": [
                {
                    "equipment_id": "22222222-2222-4222-8222-222222222222",
                    "sport": "Basketball",
                    "name": "Basketball",
                    "stock": 4,
                }
            ],
        }
    )

    assert config.sport_limits[0].sport == "Basketball"
    assert config.courts[0].operating_hours[0].opens_at.isoformat() == "06:00:00"
    assert config.courts[0].capacity is None
    assert config.equipment[0].stock == 4


def test_facility_configuration_accepts_hours_without_overriding_capacity_or_active_state() -> None:
    config = FacilityConfig.model_validate(
        {
            "courts": [
                {
                    "court_id": "11111111-1111-4111-8111-111111111111",
                    "sport": "Basketball",
                    "court_number": 1,
                    "timezone": "Asia/Kolkata",
                    "operating_hours": [
                        {"weekday": weekday, "opens_at": "06:00", "closes_at": "20:00"}
                        for weekday in range(7)
                    ],
                }
            ]
        }
    )

    assert config.courts[0].capacity is None
    assert config.courts[0].active is None
    assert len(config.courts[0].operating_hours) == 7


def test_facility_configuration_accepts_maximum_at_least_minimum() -> None:
    config = FacilityConfig.model_validate(
        {"sport_limits": [{"sport": "Basketball", "min_players": 2, "max_players": 6}]}
    )

    assert config.sport_limits[0].max_players == 6

    with pytest.raises(ValidationError, match="greater than or equal"):
        FacilityConfig.model_validate(
            {"sport_limits": [{"sport": "Basketball", "min_players": 2, "max_players": 1}]}
        )


@pytest.mark.asyncio
async def test_persistence_rejects_maximum_below_minimum() -> None:
    client = AsyncMongoClient("mongodb://localhost:27017")
    try:
        with pytest.raises(ValueError, match="maximum must be at least minimum"):
            await set_sport_player_limits(client["test"], "sport-id", 2, 1)
    finally:
        await client.close()


@pytest.mark.parametrize(
    "court_patch",
    [
        {"timezone": "Not/A_Real_Zone"},
        {"operating_hours": [{"weekday": 0, "opens_at": "20:00", "closes_at": "06:00"}]},
        {
            "operating_hours": [
                {"weekday": 0, "opens_at": "06:00", "closes_at": "20:00"},
                {"weekday": 0, "opens_at": "07:00", "closes_at": "19:00"},
            ]
        },
    ],
)
def test_facility_configuration_rejects_invalid_hours_or_timezone(court_patch) -> None:
    court = {
        "court_id": "11111111-1111-4111-8111-111111111111",
        "sport": "Basketball",
        "court_number": 1,
        "capacity": 8,
        "timezone": "Asia/Kolkata",
        "operating_hours": [
            {"weekday": 0, "opens_at": "06:00", "closes_at": "20:00"}
        ],
    }
    court.update(court_patch)

    with pytest.raises(ValidationError):
        FacilityConfig.model_validate({"courts": [court]})


def test_facility_configuration_rejects_unknown_sports_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        FacilityConfig.model_validate(
            {"sport_limits": [{"sport": "Tennis", "min_players": 2, "max_players": 4}]}
        )
    with pytest.raises(ValidationError):
        FacilityConfig.model_validate({"courts": [], "delete_all": True})
