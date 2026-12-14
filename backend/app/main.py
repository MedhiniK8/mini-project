"""FastAPI application factory and MongoDB lifespan ownership."""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings
from app.e1_concurrency import InMemoryConcurrencyService
from app.e3_persistence.mongo import MongoConnectionManager
from app.e4_communication.admin_facility_routes import router as facility_admin_router
from app.e4_communication.auth_routes import router as auth_router
from app.e4_communication.booking_routes import router as booking_router
from app.e4_communication.catalog_routes import router as catalog_router
from app.e4_communication.live_updates import CalendarBroadcaster, calendar_websocket
from app.e4_communication.routes import router


def create_app(
    settings: Settings | None = None,
    mongo_manager: MongoConnectionManager | None = None,
) -> FastAPI:
    """Build the API; no client or network connection is created at import time."""
    configured_settings = settings or Settings()
    manager = mongo_manager or MongoConnectionManager(configured_settings)
    concurrency = InMemoryConcurrencyService()
    calendar_updates = CalendarBroadcaster()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.mongo = manager
        app.state.settings = configured_settings
        app.state.concurrency = concurrency
        app.state.calendar_updates = calendar_updates
        try:
            await manager.start()
            yield
        finally:
            await manager.close()

    application = FastAPI(
        title="Sports Venue and Equipment Booking System API",
        version="0.1.0",
        lifespan=lifespan,
    )
    application.state.mongo = manager
    application.state.settings = configured_settings
    application.state.concurrency = concurrency
    application.state.calendar_updates = calendar_updates

    @application.exception_handler(RequestValidationError)
    async def validation_errors_without_secrets(
        request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        if request.url.path.startswith("/api/auth/"):
            details = [
                {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
                for item in error.errors()
            ]
            return JSONResponse(status_code=422, content={"detail": details})
        return await request_validation_exception_handler(request, error)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[configured_settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "Idempotency-Key",
        ],
    )
    application.include_router(auth_router)
    application.include_router(facility_admin_router)
    application.include_router(catalog_router)
    application.include_router(booking_router)
    application.include_router(router)
    application.add_api_websocket_route(
        "/api/ws/courts/{court_id}",
        calendar_websocket,
        name="court_calendar_updates",
    )
    return application


app = create_app()
