"""Implemented registration, liveness, and readiness routes."""

import logging
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.contracts.registration import RegistrationRequest, RegistrationResponse
from app.contracts.registration_otp import (
    RegistrationChallengeResponse,
    RegistrationResendRequest,
    RegistrationResendResponse,
    RegistrationOtpRequest,
)
from app.e3_persistence.email_outbox import EmailPayloadEncryptionUnavailable
from app.e3_persistence.mongo import (
    MongoConnectionManager,
    database_readiness,
    get_database,
)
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
from app.e4_communication.rate_limiting import check_rate_limit

router = APIRouter(prefix="/api")
_LOGGER = logging.getLogger(__name__)


@router.post(
    "/auth/register",
    response_model=RegistrationChallengeResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def register(
    registration: RegistrationRequest,
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> RegistrationChallengeResponse:
    """Validate and queue student registration verification without creating an account."""
    stage = "rate_limit_ip"
    try:
        await check_rate_limit(
            database, request, "student-register-otp-ip", getattr(request.client, "host", "unknown"), 10
        )
        stage = "rate_limit_email"
        await check_rate_limit(
            database, request, "student-register-otp-email", registration.email, 5
        )
        stage = "password_hash"
        password_hash = await hash_password(registration.password.get_secret_value())
        stage = "challenge_transaction"
        challenge_id = await start_registration_challenge(
            database,
            request.app.state.settings,
            purpose="student_registration",
            email=registration.email,
            pending_registration={
                "full_name": registration.full_name,
                "usn": registration.usn,
                "email": registration.email,
                "branch": registration.branch,
                "mobile_number": registration.mobile_number,
                "password_hash": password_hash,
            },
        )
    except RegistrationChallengeConflict as error:
        # Keep the response shape and status the same as a newly created challenge.
        # This opaque ID intentionally has no backing challenge for an existing account.
        _LOGGER.info(
            "Student registration challenge not queued: category=registration_conflict"
        )
        challenge_id = secrets.token_hex(12)
    except (RegistrationEmailUnavailable, EmailPayloadEncryptionUnavailable) as error:
        _LOGGER.warning(
            "Student registration unavailable: category=registration_email_configuration"
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Registration email service is unavailable.",
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    except HTTPException:
        raise
    except PyMongoError as error:
        mongo_code = getattr(error, "code", None)
        if not isinstance(mongo_code, int):
            mongo_code = None
        _LOGGER.warning(
            "Student registration unavailable: category=mongodb_operation_failed "
            "stage=%s error_type=%s mongo_code=%s",
            stage,
            type(error).__name__,
            mongo_code,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Registration is temporarily unavailable.",
        ) from error
    return RegistrationChallengeResponse(status="verification_required", challenge_id=challenge_id)


@router.post("/auth/register/verify", response_model=RegistrationResponse)
async def verify_registration(
    payload: RegistrationOtpRequest,
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> RegistrationResponse:
    settings = request.app.state.settings
    try:
        email = await registration_challenge_email(
            database, "student_registration", payload.challenge_id
        )
        await check_rate_limit(
            database, request, "student-register-otp-verify-ip", getattr(request.client, "host", "unknown"), 20
        )
        await check_rate_limit(
            database, request, "student-register-otp-verify-email", email or payload.challenge_id, 10
        )
        result = await verify_registration_challenge(
            database,
            settings,
            purpose="student_registration",
            challenge_id=payload.challenge_id,
            otp=payload.otp,
            session_lifetime_seconds=settings.session_lifetime_seconds,
        )
    except RegistrationChallengeConflict as error:
        # A competing registration may have claimed this identity after OTP issuance.
        # Keep this indistinguishable from an invalid challenge to avoid enumeration.
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired.") from error
    except RegistrationOtpInvalid as error:
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired.") from error
    except RegistrationChallengeUnavailable as error:
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired.") from error
    except (RegistrationEmailUnavailable, EmailPayloadEncryptionUnavailable) as error:
        # Key/configuration failures remain classified internally but do not identify a live challenge.
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired.") from error
    except HTTPException:
        raise
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Registration verification is temporarily unavailable.") from error
    account = result["account"]
    return RegistrationResponse(status="registered", email=account["email"])


@router.post("/auth/register/resend", response_model=RegistrationResendResponse)
async def resend_registration(
    payload: RegistrationResendRequest,
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> RegistrationResendResponse:
    settings = request.app.state.settings
    try:
        email = await registration_challenge_email(
            database, "student_registration", payload.challenge_id
        )
        await check_rate_limit(
            database, request, "student-register-otp-resend-ip", getattr(request.client, "host", "unknown"), 10
        )
        await check_rate_limit(
            database, request, "student-register-otp-resend-email", email or payload.challenge_id, 5
        )
        await resend_registration_challenge(
            database,
            settings,
            purpose="student_registration",
            challenge_id=payload.challenge_id,
        )
    except RegistrationOtpCooldown as error:
        # Do not distinguish a live challenge's cooldown from an unknown challenge ID.
        _LOGGER.info("Student OTP resend not queued: category=resend_cooldown")
        return RegistrationResendResponse()
    except RegistrationChallengeUnavailable as error:
        _LOGGER.info(
            "Student OTP resend not queued: category=resend_challenge_unavailable"
        )
        return RegistrationResendResponse()
    except (RegistrationEmailUnavailable, EmailPayloadEncryptionUnavailable):
        # The service defers before mutation/queueing when a challenge key is unavailable.
        _LOGGER.warning(
            "Student OTP resend not queued: category=resend_email_configuration"
        )
        return RegistrationResendResponse()
    except HTTPException:
        raise
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Registration email service is unavailable.") from error
    return RegistrationResendResponse()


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
