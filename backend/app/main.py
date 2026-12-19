"""FastAPI application factory and MongoDB lifespan ownership."""

import asyncio
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings
from app.e1_concurrency import InMemoryConcurrencyService
from app.e3_persistence.index_readiness import initialize_database_indexes
from app.e3_persistence.announcements import (
    cleanup_expired_announcements,
    extend_announcement_expiry_through_event,
)
from app.e3_persistence.mongo import MongoConnectionManager
from app.e3_persistence.outbox import deliver_calendar_events
from app.e4_communication.email_worker import email_outbox_loop
from app.e4_communication.announcement_email import announcement_email_campaign_loop
from app.e4_communication.admin_facility_routes import router as facility_admin_router
from app.e4_communication.admin_routes import router as admin_router
from app.e4_communication.admin_module_routes import router as admin_module_router
from app.e4_communication.announcement_routes import router as announcement_router
from app.e4_communication.auth_routes import router as auth_router
from app.e4_communication.booking_routes import router as booking_router
from app.e4_communication.catalog_routes import router as catalog_router
from app.e4_communication.live_updates import CalendarBroadcaster, calendar_websocket
from app.e4_communication.routes import router

_LOGGER = logging.getLogger(__name__)


def _configure_application_logging() -> None:
    """Make application INFO diagnostics visible with Uvicorn's default logging."""
    application_logger = logging.getLogger("app")
    application_logger.setLevel(logging.INFO)
    root_logger = logging.getLogger()
    if not application_logger.handlers and not root_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(levelname)s %(name)s %(message)s")
        )
        application_logger.addHandler(handler)
        application_logger.propagate = False


def create_app(
    settings: Settings | None = None,
    mongo_manager: MongoConnectionManager | None = None,
) -> FastAPI:
    """Build the API; no client or network connection is created at import time."""
    _configure_application_logging()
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
        outbox_task: asyncio.Task[None] | None = None
        email_task: asyncio.Task[None] | None = None
        announcement_cleanup_task: asyncio.Task[None] | None = None
        announcement_email_task: asyncio.Task[None] | None = None
        try:
            await manager.start()
            if manager.database is not None:
                await extend_announcement_expiry_through_event(manager.database)
                await initialize_database_indexes(manager.database)
                manager.mark_indexes_ready(True)
                outbox_task = asyncio.create_task(
                    _calendar_outbox_loop(manager.database, calendar_updates)
                )
                email_task = asyncio.create_task(
                    email_outbox_loop(manager.database, configured_settings)
                )
                announcement_cleanup_task = asyncio.create_task(
                    _announcement_cleanup_loop(manager.database)
                )
                announcement_email_task = asyncio.create_task(
                    announcement_email_campaign_loop(manager.database, configured_settings)
                )
                _LOGGER.info(
                    "Background workers scheduled: category=email_calendar_and_announcement_workers "
                    "database_indexes_ready=true"
                )
            yield
        finally:
            if outbox_task is not None:
                outbox_task.cancel()
                try:
                    await outbox_task
                except asyncio.CancelledError:
                    pass
            if email_task is not None:
                email_task.cancel()
                try:
                    await email_task
                except asyncio.CancelledError:
                    pass
            if announcement_cleanup_task is not None:
                announcement_cleanup_task.cancel()
                try:
                    await announcement_cleanup_task
                except asyncio.CancelledError:
                    pass
            if announcement_email_task is not None:
                announcement_email_task.cancel()
                try:
                    await announcement_email_task
                except asyncio.CancelledError:
                    pass
            manager.mark_indexes_ready(False)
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
        if request.url.path.startswith("/api/auth/") or request.url.path in {
            "/api/admin/register",
            "/api/admin/login",
        }:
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
    application.include_router(admin_router)
    application.include_router(admin_module_router)
    application.include_router(announcement_router)
    application.include_router(catalog_router)
    application.include_router(booking_router)
    application.include_router(router)
    application.add_api_websocket_route(
        "/api/ws/courts/{court_id}",
        calendar_websocket,
        name="court_calendar_updates",
    )
    return application


async def _calendar_outbox_loop(
    database: AsyncDatabase[dict[str, Any]],
    broadcaster: CalendarBroadcaster,
) -> None:
    while True:
        try:
            await deliver_calendar_events(database, broadcaster)
        except PyMongoError:
            _LOGGER.exception("Calendar notification outbox processing failed")
        await asyncio.sleep(1)


async def _announcement_cleanup_loop(
    database: AsyncDatabase[dict[str, Any]],
) -> None:
    """Sweep legacy announcements; MongoDB TTL indexes also enforce durable expiry."""
    while True:
        try:
            deleted = await cleanup_expired_announcements(database)
            if deleted:
                _LOGGER.info("Expired announcements removed: count=%s", deleted)
        except PyMongoError as error:
            _LOGGER.warning(
                "Announcement cleanup deferred: category=mongodb_operation_failed "
                "error_type=%s",
                type(error).__name__,
            )
        except Exception as error:
            # Do not let an unexpected cleanup failure stop legacy-record sweeps.
            # CancelledError is a BaseException and still propagates during shutdown.
            _LOGGER.error(
                "Announcement cleanup deferred: category=unexpected_cleanup_error "
                "error_type=%s",
                type(error).__name__,
            )
        await asyncio.sleep(3600)


app = create_app()
