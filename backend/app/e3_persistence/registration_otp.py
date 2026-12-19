"""Atomic registration OTP challenges and password-hash-only pending records."""

import base64
import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.e3_persistence.admin_accounts import (
    AdminEmailConflict,
    register_admin_in_transaction,
)
from app.e3_persistence.authentication import build_session_record
from app.e3_persistence.email_outbox import enqueue_email
from app.e3_persistence.registration import create_student_from_pending_in_transaction
from app.e4_communication.email_templates import registration_otp_email

OTP_TTL_SECONDS = 300
OTP_RESEND_COOLDOWN_SECONDS = 60
OTP_MAX_ATTEMPTS = 5
_LOGGER = logging.getLogger(__name__)


class RegistrationChallengeConflict(Exception):
    """A registration email or identity is already active or pending."""


class RegistrationChallengeUnavailable(Exception):
    """A challenge is absent, expired, or belongs to another registration purpose."""


class RegistrationOtpInvalid(Exception):
    """The submitted registration OTP is invalid or exhausted."""


class RegistrationOtpCooldown(Exception):
    """A registration OTP resend was requested before the cooldown elapsed."""


class RegistrationEmailUnavailable(Exception):
    """Email delivery or encrypted queueing is not configured."""


async def registration_challenge_email(
    database: AsyncDatabase[dict[str, Any]], purpose: str, challenge_id: str
) -> str | None:
    try:
        object_id = ObjectId(challenge_id)
    except Exception:
        return None
    challenge = await database["registration_challenges"].find_one(
        {"_id": object_id, "purpose": purpose}
    )
    email = challenge.get("email") if challenge else None
    return email if isinstance(email, str) else None


def _otp_digest(settings: Settings, purpose: str, email: str, challenge_id: ObjectId, otp: str) -> str:
    secret = settings.email_payload_encryption_key
    if secret is None or not secret.get_secret_value().strip():
        _LOGGER.warning(
            "Registration challenge unavailable: category=otp_digest_key_missing"
        )
        raise RegistrationEmailUnavailable
    try:
        encryption_key = base64.urlsafe_b64decode(secret.get_secret_value().encode("ascii"))
    except (ValueError, UnicodeEncodeError) as error:
        _LOGGER.warning(
            "Registration challenge unavailable: category=otp_digest_key_invalid"
        )
        raise RegistrationEmailUnavailable from error
    digest_key = hmac.new(
        encryption_key, b"courtside-registration-otp-hmac-v1", hashlib.sha256
    ).digest()
    message = f"{purpose}\0{email}\0{challenge_id}\0{otp}".encode("utf-8")
    return hmac.new(digest_key, message, hashlib.sha256).hexdigest()


def _new_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def _email_content(pending: dict[str, Any], otp: str, purpose: str):
    account_type = "administrator" if purpose == "admin_registration" else "student"
    return registration_otp_email(pending["full_name"], otp, account_type)


async def _assert_account_available(
    database: AsyncDatabase[dict[str, Any]],
    purpose: str,
    email: str,
    pending: dict[str, Any],
    session: Any,
) -> None:
    reservation = await database["account_emails"].find_one({"email": email}, session=session)
    if reservation is not None:
        raise RegistrationChallengeConflict
    if purpose == "student_registration":
        existing_user = await database["users"].find_one(
            {"$or": [{"email": email}, {"usn": pending["usn"]}]}, session=session
        )
        existing_admin = await database["admins"].find_one({"email": email}, session=session)
        if existing_user is not None or existing_admin is not None:
            raise RegistrationChallengeConflict
        return

    existing_admin = await database["admins"].find_one({"email": email}, session=session)
    existing_student = await database["users"].find_one(
        {
            "$expr": {
                "$eq": [
                    {"$toLower": {"$trim": {"input": {"$ifNull": ["$email", ""]}}}},
                    email,
                ]
            }
        },
        session=session,
    )
    if existing_admin is not None or existing_student is not None:
        raise RegistrationChallengeConflict


async def _queue_challenge_email(
    database: AsyncDatabase[dict[str, Any]],
    settings: Settings,
    *,
    challenge: dict[str, Any],
    otp: str,
    session: Any,
) -> None:
    await enqueue_email(
        database,
        event_key=f"registration-otp:{challenge['purpose']}:{challenge['_id']}:{challenge['generation']}",
        recipient=challenge["email"],
        category="registration_otp",
        content=_email_content(challenge["registration"], otp, challenge["purpose"]),
        settings=settings,
        session=session,
    )


async def start_registration_challenge(
    database: AsyncDatabase[dict[str, Any]],
    settings: Settings,
    *,
    purpose: Literal["student_registration", "admin_registration"],
    email: str,
    pending_registration: dict[str, Any],
) -> str:
    """Persist a pending registration and encrypted OTP email in one transaction."""
    if not settings.brevo_configured:
        _LOGGER.warning(
            "Registration challenge unavailable: category=brevo_configuration_incomplete"
        )
        raise RegistrationEmailUnavailable
    now = datetime.now(timezone.utc)
    challenge_id = ObjectId()
    otp = _new_otp()
    challenge = {
        "_id": challenge_id,
        "purpose": purpose,
        "email": email.strip().lower(),
        "registration": pending_registration,
        "otp_digest": _otp_digest(settings, purpose, email.strip().lower(), challenge_id, otp),
        "encryption_key_id": settings.email_payload_encryption_key_id,
        "attempts": 0,
        "generation": 1,
        "created_at": now,
        "last_sent_at": now,
        "expires_at": now + timedelta(seconds=OTP_TTL_SECONDS),
    }

    async def transaction_body(session: Any) -> None:
        await database["registration_challenges"].delete_one(
            {"email": challenge["email"], "expires_at": {"$lte": now}}, session=session
        )
        await _assert_account_available(
            database, purpose, challenge["email"], pending_registration, session
        )
        existing_pending = await database["registration_challenges"].find_one(
            {"email": challenge["email"]}, session=session
        )
        if existing_pending is not None:
            raise RegistrationChallengeConflict
        await database["registration_challenges"].insert_one(challenge, session=session)
        await _queue_challenge_email(
            database, settings, challenge=challenge, otp=otp, session=session
        )

    try:
        async with database.client.start_session() as session:
            await session.with_transaction(transaction_body)
    except DuplicateKeyError as error:
        raise RegistrationChallengeConflict from error
    _LOGGER.info(
        "Registration email queued: category=registration_otp purpose=%s",
        purpose,
    )
    return str(challenge_id)


async def resend_registration_challenge(
    database: AsyncDatabase[dict[str, Any]],
    settings: Settings,
    *,
    purpose: Literal["student_registration", "admin_registration"],
    challenge_id: str,
) -> None:
    if not settings.brevo_configured:
        _LOGGER.warning(
            "Registration resend unavailable: category=brevo_configuration_incomplete"
        )
        raise RegistrationEmailUnavailable
    try:
        object_id = ObjectId(challenge_id)
    except Exception as error:
        raise RegistrationChallengeUnavailable from error
    now = datetime.now(timezone.utc)
    otp = _new_otp()
    outcome = "unavailable"

    async def transaction_body(session: Any) -> None:
        nonlocal outcome, otp
        collection = database["registration_challenges"]
        existing = await collection.find_one(
            {"_id": object_id, "purpose": purpose}, session=session
        )
        if existing is None or existing.get("expires_at") <= now:
            return
        if existing.get("encryption_key_id", "primary") != settings.email_payload_encryption_key_id:
            outcome = "key_unavailable"
            return
        digest = _otp_digest(settings, purpose, existing["email"], object_id, otp)
        while hmac.compare_digest(digest, existing["otp_digest"]):
            otp = _new_otp()
            digest = _otp_digest(settings, purpose, existing["email"], object_id, otp)
        challenge = await collection.find_one_and_update(
            {
                "_id": object_id,
                "purpose": purpose,
                "expires_at": {"$gt": now},
                "last_sent_at": {"$lte": now - timedelta(seconds=OTP_RESEND_COOLDOWN_SECONDS)},
            },
            {
                "$set": {
                    "otp_digest": digest,
                    "last_sent_at": now,
                    "expires_at": now + timedelta(seconds=OTP_TTL_SECONDS),
                    "attempts": 0,
                },
                "$inc": {"generation": 1},
            },
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        if challenge is None:
            if existing.get("expires_at") > now:
                outcome = "cooldown"
            return
        await _queue_challenge_email(
            database, settings, challenge=challenge, otp=otp, session=session
        )
        outcome = "queued"

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)
    if outcome == "cooldown":
        raise RegistrationOtpCooldown
    if outcome == "key_unavailable":
        _LOGGER.warning(
            "Registration resend not queued: category=encryption_key_id_unavailable"
        )
        raise RegistrationEmailUnavailable
    if outcome != "queued":
        raise RegistrationChallengeUnavailable
    _LOGGER.info(
        "Registration resend queued: category=registration_otp purpose=%s",
        purpose,
    )


async def verify_registration_challenge(
    database: AsyncDatabase[dict[str, Any]],
    settings: Settings,
    *,
    purpose: Literal["student_registration", "admin_registration"],
    challenge_id: str,
    otp: str,
    session_lifetime_seconds: int,
) -> dict[str, Any]:
    """Atomically consume a correct OTP and create the account in the same transaction."""
    try:
        object_id = ObjectId(challenge_id)
    except Exception as error:
        raise RegistrationChallengeUnavailable from error
    now = datetime.now(timezone.utc)
    result: dict[str, Any] = {"status": "unavailable"}

    async def transaction_body(session: Any) -> None:
        nonlocal result
        collection = database["registration_challenges"]
        challenge = await collection.find_one(
            {"_id": object_id, "purpose": purpose}, session=session
        )
        if challenge is None or challenge.get("expires_at") <= now:
            result = {"status": "unavailable"}
            return
        if challenge.get("encryption_key_id", "primary") != settings.email_payload_encryption_key_id:
            raise RegistrationEmailUnavailable
        if challenge.get("attempts", 0) >= OTP_MAX_ATTEMPTS:
            result = {"status": "attempts_exhausted"}
            return
        expected = _otp_digest(settings, purpose, challenge["email"], object_id, otp)
        if not hmac.compare_digest(challenge["otp_digest"], expected):
            updated = await collection.find_one_and_update(
                {
                    "_id": object_id,
                    "purpose": purpose,
                    "expires_at": {"$gt": now},
                    "attempts": {"$lt": OTP_MAX_ATTEMPTS},
                    "otp_digest": challenge["otp_digest"],
                },
                {"$inc": {"attempts": 1}},
                return_document=ReturnDocument.AFTER,
                session=session,
            )
            result = {
                "status": "attempts_exhausted"
                if updated is not None and updated["attempts"] >= OTP_MAX_ATTEMPTS
                else "invalid"
            }
            return

        pending = challenge["registration"]
        if purpose == "student_registration":
            user = await create_student_from_pending_in_transaction(database, pending, session)
            created = {"status": "verified", "account": user}
        else:
            admin_id = ObjectId()
            token, csrf_token, expires_at, session_document = build_session_record(
                None, session_lifetime_seconds, account_type="admin", user_id=admin_id
            )
            admin = await register_admin_in_transaction(
                database,
                pending["full_name"],
                pending["email"],
                pending["mobile_number"],
                pending["password_hash"],
                admin_id,
                session,
                session_document,
            )
            created = {
                "status": "verified",
                "account": admin,
                "session": (token, csrf_token, expires_at),
            }
        deleted = await collection.delete_one(
            {
                "_id": object_id,
                "purpose": purpose,
                "otp_digest": challenge["otp_digest"],
                "attempts": challenge.get("attempts", 0),
                "expires_at": {"$gt": now},
            },
            session=session,
        )
        if deleted.deleted_count != 1:
            raise RegistrationChallengeUnavailable
        result = created

    try:
        async with database.client.start_session() as session:
            await session.with_transaction(transaction_body)
    except (DuplicateKeyError, AdminEmailConflict) as error:
        raise RegistrationChallengeConflict from error
    if result["status"] == "invalid":
        raise RegistrationOtpInvalid
    if result["status"] == "attempts_exhausted":
        raise RegistrationOtpInvalid("attempts_exhausted")
    if result["status"] != "verified":
        raise RegistrationChallengeUnavailable
    return result
