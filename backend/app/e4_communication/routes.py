"""Implemented liveness and readiness routes; business routes remain planned."""

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from app.e3_persistence.mongo import MongoConnectionManager, database_readiness

router = APIRouter(prefix="/api")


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
