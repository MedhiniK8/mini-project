"""Student login, logout, and cookie-backed session routes."""

import secrets
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings
from app.e3_persistence.authentication import (
    InvalidCredentials,
    authenticate_account,
    authenticate_student,
    change_student_password,
    create_session,
    delete_session,
    get_session,
    update_student_profile,
)
from app.contracts.registration import validate_full_name_text, validate_mobile_text
from app.e3_persistence.mongo import get_database
from app.e4_communication.rate_limiting import check_rate_limit


router = APIRouter(prefix="/api/auth")


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=254)
    password: SecretStr


class StudentView(BaseModel):
    full_name: str
    usn: str
    email: str
    branch: str
    mobile_number: str


class SessionResponse(BaseModel):
    user: StudentView
    csrf_token: str


class CommonAdminView(BaseModel):
    id: str
    full_name: str
    email: str
    mobile_number: str
    account_type: Literal["admin"] = "admin"


class CommonLoginResponse(BaseModel):
    account_type: Literal["student", "admin"]
    user: StudentView | CommonAdminView
    csrf_token: str


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2, max_length=100)
    mobile_number: str = Field(min_length=10, max_length=10)

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return validate_full_name_text(value)

    @field_validator("mobile_number")
    @classmethod
    def validate_mobile(cls, value: str) -> str:
        return validate_mobile_text(value)


class PasswordUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: SecretStr
    new_password: SecretStr
    confirm_password: SecretStr

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret) < 8 or not secret.strip():
            raise ValueError("Password must contain at least 8 characters and not be whitespace-only.")
        return value

    @model_validator(mode="after")
    def passwords_match(self) -> "PasswordUpdateRequest":
        if self.new_password.get_secret_value() != self.confirm_password.get_secret_value():
            raise ValueError("New password and confirmation must match.")
        return self


def _student_view(user: dict[str, Any]) -> StudentView:
    return StudentView(
        full_name=user["full_name"],
        usn=user["usn"],
        email=user["email"],
        branch=user["branch"],
        mobile_number=user["mobile_number"],
    )


async def require_student(
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> tuple[dict[str, Any], dict[str, Any]]:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Please log in to continue.",
        )
    try:
        result = await get_session(database, token)
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication storage is temporarily unavailable.",
        ) from error
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has expired. Please log in again.",
        )
    session, user = result
    if session.get("account_type", "student") != "student":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student access required.",
        )
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        csrf = request.headers.get("x-csrf-token")
        if origin != settings.frontend_origin or not csrf or not secrets.compare_digest(
            csrf, session["csrf_token"]
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="The request could not be verified.",
            )
    return session, user


async def optional_student(
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> dict[str, Any] | None:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        return None
    try:
        result = await get_session(database, token)
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication storage is temporarily unavailable.",
        ) from error
    if result is None:
        return None
    session, user = result
    return user if session.get("account_type", "student") == "student" else None


@router.post("/login", response_model=SessionResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> SessionResponse:
    settings: Settings = request.app.state.settings
    if request.headers.get("origin") != settings.frontend_origin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The request could not be verified.",
        )
    try:
        user = await authenticate_student(
            database,
            payload.email,
            payload.password.get_secret_value(),
        )
        token, csrf_token, _ = await create_session(
            database,
            user["usn"],
            settings.session_lifetime_seconds,
            account_type="student",
            user_id=user.get("_id"),
        )
    except InvalidCredentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
        ) from None
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login is temporarily unavailable.",
        ) from error

    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_lifetime_seconds,
        httponly=True,
        secure=settings.session_cookie_is_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    return SessionResponse(user=_student_view(user), csrf_token=csrf_token)


@router.post("/common-login", response_model=CommonLoginResponse)
async def common_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> CommonLoginResponse:
    settings: Settings = request.app.state.settings
    if request.headers.get("origin") != settings.frontend_origin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The request could not be verified.",
        )
    try:
        client_host = getattr(request.client, "host", "unknown")
        await check_rate_limit(database, request, "common-login", client_host, 20)
        await check_rate_limit(database, request, "common-login-email", payload.email, 10)
        account_type, account = await authenticate_account(
            database,
            payload.email,
            payload.password.get_secret_value(),
        )
    except InvalidCredentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
        ) from None
    except HTTPException:
        raise
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login is temporarily unavailable.",
        ) from error

    try:
        token, csrf_token, _ = await create_session(
            database,
            account.get("usn") if account_type == "student" else None,
            settings.session_lifetime_seconds,
            account_type=account_type,
            user_id=account.get("_id"),
        )
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login is temporarily unavailable.",
        ) from error

    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_lifetime_seconds,
        httponly=True,
        secure=settings.session_cookie_is_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    if account_type == "admin":
        user_view: StudentView | CommonAdminView = CommonAdminView(
            id=str(account["_id"]),
            full_name=account["full_name"],
            email=account["email"],
            mobile_number=account["mobile_number"],
        )
    else:
        user_view = _student_view(account)
    return CommonLoginResponse(
        account_type=account_type,
        user=user_view,
        csrf_token=csrf_token,
    )


@router.get("/me", response_model=SessionResponse)
async def current_student(
    session_and_user: tuple[dict[str, Any], dict[str, Any]] = Depends(require_student),
) -> SessionResponse:
    session, user = session_and_user
    return SessionResponse(
        user=_student_view(user),
        csrf_token=session["csrf_token"],
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    session_and_user: tuple[dict[str, Any], dict[str, Any]] = Depends(require_student),
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> Response:
    del session_and_user
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        try:
            await delete_session(database, token)
        except PyMongoError as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Logout is temporarily unavailable.",
            ) from error
    response.delete_cookie(
        key=settings.session_cookie_name,
        httponly=True,
        secure=settings.session_cookie_is_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.put("/profile", response_model=StudentView)
async def update_profile(
    payload: ProfileUpdateRequest,
    session_and_user: tuple[dict[str, Any], dict[str, Any]] = Depends(require_student),
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> StudentView:
    _, user = session_and_user
    try:
        updated = await update_student_profile(
            database,
            user["usn"],
            payload.full_name,
            payload.mobile_number,
        )
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Profile could not be updated.",
        ) from error
    if updated is None:
        raise HTTPException(status_code=404, detail="Student account not found.")
    return _student_view(updated)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def update_password(
    payload: PasswordUpdateRequest,
    session_and_user: tuple[dict[str, Any], dict[str, Any]] = Depends(require_student),
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> Response:
    session, user = session_and_user
    try:
        await change_student_password(
            database,
            user["usn"],
            payload.current_password.get_secret_value(),
            payload.new_password.get_secret_value(),
            session["session_id"],
        )
    except InvalidCredentials:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        ) from None
    except PyMongoError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password could not be changed.",
        ) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
