"""Admin registration, login, sessions, and authorization."""

import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings
from app.contracts.registration import validate_full_name_text, validate_mobile_text
from app.e3_persistence.admin_accounts import (
    AdminEmailConflict,
    AdminCredentialsError,
    authenticate_admin,
    register_admin,
)
from app.e3_persistence.authentication import create_session, get_session, delete_session
from app.e3_persistence.mongo import get_database
from app.e4_communication.rate_limiting import check_rate_limit


router = APIRouter(prefix="/api/admin")

class AdminRegistrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    mobile_number: str = Field(min_length=10, max_length=10)
    password: SecretStr
    confirm_password: SecretStr
    registration_secret: SecretStr

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return validate_full_name_text(value)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().lower()
        if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
            raise ValueError("Enter a valid email address")
        return value

    @field_validator("mobile_number")
    @classmethod
    def validate_mobile(cls, value: str) -> str:
        return validate_mobile_text(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret) < 8 or not secret.strip():
            raise ValueError("Password must contain at least 8 characters")
        return value

    @model_validator(mode="after")
    def passwords_match(self) -> "AdminRegistrationRequest":
        if self.password.get_secret_value() != self.confirm_password.get_secret_value():
            raise ValueError("Password and confirmation must match")
        return self


class AdminLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=254)
    password: SecretStr


class AdminView(BaseModel):
    id: str
    full_name: str
    email: str
    mobile_number: str
    account_type: str = "admin"


class AdminSessionResponse(BaseModel):
    user: AdminView
    csrf_token: str


def _admin_view(admin: dict[str, Any]) -> AdminView:
    return AdminView(
        id=str(admin["_id"]),
        full_name=admin["full_name"],
        email=admin["email"],
        mobile_number=admin["mobile_number"],
    )


async def require_admin(
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> tuple[dict[str, Any], dict[str, Any]]:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail="Please log in to continue.")
    try:
        result = await get_session(database, token)
    except PyMongoError:
        raise HTTPException(status_code=503, detail="Authentication storage is temporarily unavailable.")
    if result is None:
        raise HTTPException(status_code=401, detail="Your session has expired.")
    session, account = result
    if session.get("account_type", "student") != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    if account.get("deleted", False):
        raise HTTPException(status_code=403, detail="This administrator account is unavailable.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        csrf = request.headers.get("x-csrf-token")
        if origin != settings.frontend_origin or not csrf or not secrets.compare_digest(
            csrf, session["csrf_token"]
        ):
            raise HTTPException(status_code=403, detail="The request could not be verified.")
    return session, account


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=AdminSessionResponse)
async def register(
    payload: AdminRegistrationRequest,
    request: Request,
    response: Response,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> AdminSessionResponse:
    settings: Settings = request.app.state.settings
    if request.headers.get("origin") != settings.frontend_origin:
        raise HTTPException(status_code=403, detail="The request could not be verified.")
    try:
        await check_rate_limit(
            database,
            request,
            "admin-register",
            getattr(request.client, "host", "unknown"),
            10,
        )
        await check_rate_limit(
            database,
            request,
            "admin-register-email",
            payload.email,
            5,
        )
    except HTTPException:
        raise
    except PyMongoError:
        raise HTTPException(status_code=503, detail="Rate limiting is temporarily unavailable.")
    configured_secret = settings.admin_registration_secret
    if configured_secret is None:
        raise HTTPException(status_code=503, detail="Administrator registration is unavailable.")
    if not secrets.compare_digest(
        payload.registration_secret.get_secret_value(),
        configured_secret.get_secret_value(),
    ):
        raise HTTPException(status_code=403, detail="Administrator registration secret is invalid.")

    try:
        admin = await register_admin(
            database,
            payload.full_name,
            payload.email,
            payload.mobile_number,
            payload.password.get_secret_value(),
        )
    except AdminEmailConflict:
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    except PyMongoError:
        raise HTTPException(status_code=503, detail="Administrator registration is temporarily unavailable.")

    try:
        token, csrf_token, _ = await create_session(
            database,
            None,
            settings.session_lifetime_seconds,
            account_type="admin",
            user_id=admin["_id"],
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Administrator session could not be created.") from error
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_lifetime_seconds,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/",
    )
    return AdminSessionResponse(user=_admin_view(admin), csrf_token=csrf_token)


@router.post("/login", response_model=AdminSessionResponse)
async def login(
    payload: AdminLoginRequest,
    request: Request,
    response: Response,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> AdminSessionResponse:
    settings: Settings = request.app.state.settings
    if request.headers.get("origin") != settings.frontend_origin:
        raise HTTPException(status_code=403, detail="The request could not be verified.")
    try:
        await check_rate_limit(
            database,
            request,
            "admin-login",
            getattr(request.client, "host", "unknown"),
            20,
        )
        await check_rate_limit(
            database,
            request,
            "admin-login-email",
            payload.email,
            10,
        )
    except HTTPException:
        raise
    except PyMongoError:
        raise HTTPException(status_code=503, detail="Rate limiting is temporarily unavailable.")
    try:
        admin = await authenticate_admin(
            database,
            payload.email,
            payload.password.get_secret_value(),
        )
    except AdminCredentialsError:
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    except PyMongoError:
        raise HTTPException(status_code=503, detail="Admin login is temporarily unavailable.")

    try:
        token, csrf_token, _ = await create_session(
            database,
            None,
            settings.session_lifetime_seconds,
            account_type="admin",
            user_id=admin["_id"],
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Administrator session could not be created.") from error
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_lifetime_seconds,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/",
    )
    return AdminSessionResponse(user=_admin_view(admin), csrf_token=csrf_token)


@router.get("/me", response_model=AdminSessionResponse)
async def current_admin(
    session_and_admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
) -> AdminSessionResponse:
    session, admin = session_and_admin
    return AdminSessionResponse(user=_admin_view(admin), csrf_token=session["csrf_token"])


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    session_and_admin: tuple[dict[str, Any], dict[str, Any]] = Depends(require_admin),
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> Response:
    del session_and_admin
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        await delete_session(database, token)
    response.delete_cookie(
        key=settings.session_cookie_name,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="strict",
        path="/",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
