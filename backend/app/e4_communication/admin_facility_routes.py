"""Protected API for editing MongoDB-backed facility limits and capacities."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.e3_persistence.facility import (
    FacilityConfigurationConflict,
    FacilityRecordNotFound,
    set_court_capacity,
    set_sport_player_limits,
)
from app.e3_persistence.mongo import get_database
from app.e4_communication.admin_auth import require_admin_token


router = APIRouter(
    prefix="/api/admin/facility",
    tags=["facility administration"],
    dependencies=[Depends(require_admin_token)],
)


class PlayerLimitsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_players: int = Field(strict=True, gt=0)
    max_players: int = Field(strict=True, gt=0)

    @model_validator(mode="after")
    def maximum_must_cover_minimum(self) -> "PlayerLimitsUpdate":
        if self.max_players < self.min_players:
            raise ValueError("max_players must be greater than or equal to min_players.")
        return self


class CourtCapacityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capacity: int = Field(strict=True, gt=0)


@router.put("/sports/{sport_id}/player-limits")
async def update_sport_player_limits(
    sport_id: UUID,
    payload: PlayerLimitsUpdate,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> dict[str, Any]:
    try:
        await set_sport_player_limits(
            database,
            str(sport_id),
            payload.min_players,
            payload.max_players,
        )
    except FacilityRecordNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sport was not found.",
        ) from error
    except FacilityConfigurationConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Sport configuration could not be updated.",
        ) from error
    return {
        "sport_id": str(sport_id),
        "min_players": payload.min_players,
        "max_players": payload.max_players,
        "configured": True,
    }


@router.put("/courts/{court_id}/capacity")
async def update_court_capacity(
    court_id: UUID,
    payload: CourtCapacityUpdate,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> dict[str, Any]:
    try:
        await set_court_capacity(database, str(court_id), payload.capacity)
    except FacilityRecordNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Court was not found.",
        ) from error
    except FacilityConfigurationConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Court capacity could not be updated.",
        ) from error
    return {
        "court_id": str(court_id),
        "capacity": payload.capacity,
        "configured": True,
    }
