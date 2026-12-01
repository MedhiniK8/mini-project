"""FastAPI application factory and MongoDB lifespan ownership."""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings
from app.e3_persistence.mongo import MongoConnectionManager
from app.e4_communication.routes import router


def create_app(
    settings: Settings | None = None,
    mongo_manager: MongoConnectionManager | None = None,
) -> FastAPI:
    """Build the API; no client or network connection is created at import time."""
    configured_settings = settings or Settings()
    manager = mongo_manager or MongoConnectionManager(configured_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.mongo = manager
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

    @application.exception_handler(RequestValidationError)
    async def validation_errors_without_secrets(
        request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        if request.url.path == "/api/auth/register":
            details = [
                {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
                for item in error.errors()
            ]
            return JSONResponse(status_code=422, content={"detail": details})
        return await request_validation_exception_handler(request, error)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[configured_settings.frontend_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    application.include_router(router)
    return application


app = create_app()
