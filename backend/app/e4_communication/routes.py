"""Implemented registration, liveness, and readiness routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.contracts.registration import RegistrationRequest, RegistrationResponse
from app.e3_persistence.mongo import (
    MongoConnectionManager,
    database_readiness,
    get_database,
)
from app.e3_persistence.registration import create_student

router = APIRouter(prefix="/api")


@router.post(
    "/auth/register",
    response_model=RegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    registration: RegistrationRequest,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> RegistrationResponse:
    """Create a student account without exposing either password field or its hash."""
    try:
        email = await create_student(database, registration)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except DuplicateKeyError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this USN or generated email already exists.",
        ) from error
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Registration storage is temporarily unavailable.",
        ) from error
    return RegistrationResponse(status="registered", email=email)


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness check independent of database configuration or availability."""
    return {"status": "ok", "service": "sports-booking-api"}


@router.get("/ready")
async def readiness(request: Request) -> JSONResponse:
    """Explicitly report whether optional MongoDB connectivity has been verified."""
    manager: MongoConnectionManager = request.app.state.mongo
    database = await database_readiness(manager)
    code = status.HTTP_200_OK if database == "connected" else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=code,
        content={"status": "ready" if database == "connected" else "not_ready", "database": database},
    )
