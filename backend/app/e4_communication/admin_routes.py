"""Admin registration, login, sessions, and authorization."""

import re
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from bson import ObjectId
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings
from app.contracts.registration import validate_full_name_text, validate_mobile_text
from app.contracts.registration_otp import (
    RegistrationChallengeResponse,
    RegistrationOtpRequest,
    RegistrationResendRequest,
    RegistrationResendResponse,
)
from app.e3_persistence.admin_accounts import (
    AdminEmailConflict,
    AdminCredentialsError,
    authenticate_admin,
)
from app.e3_persistence.authentication import create_session, get_session, delete_session
from app.e3_persistence.email_outbox import EmailPayloadEncryptionUnavailable
from app.e3_persistence.passwords import hash_password
from app.e3_persistence.registration_otp import (
    RegistrationChallengeConflict,
    RegistrationChallengeUnavailable,
    RegistrationEmailUnavailable,
    RegistrationOtpCooldown,
    RegistrationOtpInvalid,
    registration_challenge_email,
    resend_registration_challenge,
    start_registration_challenge,
    verify_registration_challenge,
)
from app.e3_persistence.mongo import get_database
from app.e4_communication.rate_limiting import check_rate_limit


router = APIRouter(prefix="/api/admin")

_EMAIL_LOCAL_PART = re.compile(
    r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
)
_EMAIL_DOMAIN_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


def _normalize_admin_email(value: str) -> str:
    normalized = value.strip().lower()
    if len(normalized) > 254 or any(char.isspace() for char in normalized):
        raise ValueError("Enter a valid email address")
    if normalized.count("@") != 1:
        raise ValueError("Enter a valid email address")
    local, domain = normalized.rsplit("@", 1)
    if not local or len(local) > 64 or _EMAIL_LOCAL_PART.fullmatch(local) is None:
        raise ValueError("Enter a valid email address")
    labels = domain.split(".")
    if (
        len(domain) > 253
        or len(labels) < 2
        or any(not label or len(label) > 63 or _EMAIL_DOMAIN_LABEL.fullmatch(label) is None for label in labels)
    ):
        raise ValueError("Enter a valid email address")
    return normalized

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
        return _normalize_admin_email(value)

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


@router.post("/register", status_code=status.HTTP_202_ACCEPTED, response_model=RegistrationChallengeResponse)
async def register(
    payload: AdminRegistrationRequest,
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> RegistrationChallengeResponse:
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
        password_hash = await hash_password(payload.password.get_secret_value())
        challenge_id = await start_registration_challenge(
            database,
            settings,
            purpose="admin_registration",
            email=payload.email,
            pending_registration={
                "full_name": payload.full_name,
                "email": payload.email,
                "mobile_number": payload.mobile_number,
                "password_hash": password_hash,
            },
        )
    except (AdminEmailConflict, RegistrationChallengeConflict) as error:
        # Keep duplicate registrations indistinguishable from newly issued challenges.
        challenge_id = secrets.token_hex(12)
    except (RegistrationEmailUnavailable, EmailPayloadEncryptionUnavailable) as error:
        raise HTTPException(status_code=503, detail="Registration email service is unavailable.") from error
    except HTTPException:
        raise
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Administrator registration is temporarily unavailable.") from error
    return RegistrationChallengeResponse(status="verification_required", challenge_id=challenge_id)


@router.post("/register/verify", response_model=AdminSessionResponse)
async def verify_registration(
    payload: RegistrationOtpRequest,
    request: Request,
    response: Response,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> AdminSessionResponse:
    settings: Settings = request.app.state.settings
    if request.headers.get("origin") != settings.frontend_origin:
        raise HTTPException(status_code=403, detail="The request could not be verified.")
    try:
        email = await registration_challenge_email(
            database, "admin_registration", payload.challenge_id
        )
        await check_rate_limit(database, request, "admin-register-otp-verify-ip", getattr(request.client, "host", "unknown"), 20)
        await check_rate_limit(database, request, "admin-register-otp-verify-email", email or payload.challenge_id, 10)
        result = await verify_registration_challenge(
            database,
            settings,
            purpose="admin_registration",
            challenge_id=payload.challenge_id,
            otp=payload.otp,
            session_lifetime_seconds=settings.session_lifetime_seconds,
        )
    except (
        RegistrationChallengeConflict,
        RegistrationOtpInvalid,
        RegistrationChallengeUnavailable,
        RegistrationEmailUnavailable,
        EmailPayloadEncryptionUnavailable,
    ) as error:
        raise HTTPException(
            status_code=400,
            detail="Verification code is invalid or expired.",
        ) from error
    except HTTPException:
        raise
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Registration verification is temporarily unavailable.") from error

    token, csrf_token, _ = result["session"]
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_lifetime_seconds,
        httponly=True,
        secure=settings.session_cookie_is_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    return AdminSessionResponse(user=_admin_view(result["account"]), csrf_token=csrf_token)


@router.post("/register/resend", response_model=RegistrationResendResponse)
async def resend_registration(
    payload: RegistrationResendRequest,
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> RegistrationResendResponse:
    settings: Settings = request.app.state.settings
    if request.headers.get("origin") != settings.frontend_origin:
        raise HTTPException(status_code=403, detail="The request could not be verified.")
    try:
        email = await registration_challenge_email(
            database, "admin_registration", payload.challenge_id
        )
        await check_rate_limit(database, request, "admin-register-otp-resend-ip", getattr(request.client, "host", "unknown"), 10)
        await check_rate_limit(database, request, "admin-register-otp-resend-email", email or payload.challenge_id, 5)
        await resend_registration_challenge(
            database,
            settings,
            purpose="admin_registration",
            challenge_id=payload.challenge_id,
        )
    except (
        RegistrationOtpCooldown,
        RegistrationChallengeUnavailable,
        RegistrationEmailUnavailable,
        EmailPayloadEncryptionUnavailable,
    ):
        # Cooldown, invalid IDs, expiry, and unavailable email keys all share one response.
        return RegistrationResendResponse()
    except HTTPException:
        raise
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Registration email service is unavailable.") from error
    return RegistrationResendResponse()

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
        secure=settings.session_cookie_is_secure,
        samesite=settings.session_cookie_samesite,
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
        secure=settings.session_cookie_is_secure,
        samesite=settings.session_cookie_samesite,
        path="/",
    )
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
