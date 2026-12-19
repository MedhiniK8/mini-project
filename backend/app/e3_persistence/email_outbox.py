"""Durable, deduplicated email event storage and worker leases."""

import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from bson import ObjectId
from cryptography.fernet import Fernet, InvalidToken
from pymongo import ASCENDING, ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.e4_communication.email_service import EmailContent

MAX_EMAIL_ATTEMPTS = 5
EMAIL_LEASE_SECONDS = 120
MAX_EMAIL_RETRY_SECONDS = 300
EMAIL_KEY_DEFER_SECONDS = 60
DEFAULT_EMAIL_KEY_ID = "primary"
PLAINTEXT_EMAIL_CATEGORIES = frozenset({"infrastructure_test"})
_LOGGER = logging.getLogger(__name__)


class EmailPayloadError(Exception):
    """A queued message cannot be safely decoded for delivery."""


class EmailPayloadEncryptionUnavailable(Exception):
    """Sensitive messages cannot be queued without the backend encryption key."""


async def ensure_email_outbox_indexes(database: AsyncDatabase[dict[str, Any]]) -> None:
    await database["email_outbox"].create_index(
        [("event_key", ASCENDING)], unique=True, name="uq_email_outbox_event_key"
    )
    await database["email_outbox"].create_index(
        [("status", ASCENDING), ("available_at", ASCENDING), ("created_at", ASCENDING)],
        name="ix_email_outbox_status_available",
    )
    await database["email_outbox"].create_index(
        [("status", ASCENDING), ("lease_until", ASCENDING)],
        name="ix_email_outbox_status_lease",
    )


def _fernet(settings: Settings) -> Fernet:
    key = settings.email_payload_encryption_key
    if key is None or not key.get_secret_value().strip():
        _LOGGER.warning(
            "Email payload encryption unavailable: category=payload_encryption_key_missing"
        )
        raise EmailPayloadEncryptionUnavailable
    try:
        return Fernet(key.get_secret_value().encode("ascii"))
    except (ValueError, UnicodeEncodeError) as error:
        _LOGGER.warning(
            "Email payload encryption unavailable: category=payload_encryption_key_invalid"
        )
        raise EmailPayloadEncryptionUnavailable from error


def encrypt_email_content(settings: Settings, content: EmailContent) -> str:
    payload = json.dumps(
        {"subject": content.subject, "text": content.text, "html": content.html},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return _fernet(settings).encrypt(payload).decode("ascii")


def decrypt_email_content(settings: Settings, token: str) -> EmailContent:
    try:
        payload = json.loads(_fernet(settings).decrypt(token.encode("ascii")))
        return EmailContent(
            subject=payload["subject"], text=payload["text"], html=payload["html"]
        )
    except EmailPayloadEncryptionUnavailable:
        raise
    except InvalidToken as error:
        # A bad key and modified ciphertext are indistinguishable. Keep the event
        # recoverable; never fall back to or emit unencrypted content.
        raise EmailPayloadEncryptionUnavailable from error
    except (KeyError, TypeError, ValueError, UnicodeEncodeError, UnicodeDecodeError) as error:
        raise EmailPayloadError from error


async def enqueue_email(
    database: AsyncDatabase[dict[str, Any]],
    *,
    event_key: str,
    recipient: str,
    category: str,
    content: EmailContent,
    settings: Settings,
    non_sensitive: bool = False,
    session: Any | None = None,
) -> bool:
    """Insert one email event. Return False when the event key already exists."""
    now = datetime.now(timezone.utc)
    document: dict[str, Any] = {
        "_id": ObjectId(),
        "event_key": event_key,
        "recipient": recipient,
        "category": category,
        "status": "pending",
        "attempts": 0,
        "created_at": now,
        "available_at": now,
    }
    if non_sensitive:
        if category not in PLAINTEXT_EMAIL_CATEGORIES:
            raise ValueError("Plaintext payloads are restricted to infrastructure test email.")
        document["payload"] = {
            "subject": content.subject,
            "text": content.text,
            "html": content.html,
        }
        document["payload_encrypted"] = False
    else:
        document["encrypted_payload"] = encrypt_email_content(settings, content)
        document["payload_encrypted"] = True
        document["encryption_key_id"] = settings.email_payload_encryption_key_id

    try:
        await database["email_outbox"].insert_one(document, session=session)
    except DuplicateKeyError:
        if session is not None:
            raise
        return False
    return True


async def claim_email(
    database: AsyncDatabase[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    now = now or datetime.now(timezone.utc)
    lease_token = secrets.token_urlsafe(24)
    return await database["email_outbox"].find_one_and_update(
        {
            "attempts": {"$lt": MAX_EMAIL_ATTEMPTS},
            "$or": [
                {"status": "pending", "available_at": {"$lte": now}},
                {"status": "processing", "lease_until": {"$lte": now}},
            ],
        },
        {
            "$set": {
                "status": "processing",
                "lease_token": lease_token,
                "lease_until": now + timedelta(seconds=EMAIL_LEASE_SECONDS),
            },
            "$inc": {"attempts": 1},
        },
        sort=[("available_at", ASCENDING), ("created_at", ASCENDING)],
        return_document=ReturnDocument.AFTER,
    )


async def finish_email_delivery(
    database: AsyncDatabase[dict[str, Any]], event: dict[str, Any]
) -> bool:
    result = await database["email_outbox"].update_one(
        {
            "event_key": event["event_key"],
            "status": "processing",
            "lease_token": event["lease_token"],
        },
        {
            "$set": {"status": "delivered", "delivered_at": datetime.now(timezone.utc)},
            "$unset": {"lease_token": "", "lease_until": "", "error_category": ""},
        },
    )
    return result.modified_count == 1


def retry_delay_seconds(attempt: int) -> int:
    return min(2 ** max(0, min(attempt - 1, 8)), MAX_EMAIL_RETRY_SECONDS)


async def fail_email_delivery(
    database: AsyncDatabase[dict[str, Any]],
    event: dict[str, Any],
    error_category: str,
    *,
    retryable: bool,
    retry_after_seconds: int | None = None,
    now: datetime | None = None,
) -> str:
    now = now or datetime.now(timezone.utc)
    terminal = not retryable or event["attempts"] >= MAX_EMAIL_ATTEMPTS
    updates: dict[str, Any] = {
        "$set": {
            "status": "failed" if terminal else "pending",
            "error_category": error_category,
        },
        "$unset": {"lease_token": "", "lease_until": ""},
    }
    if terminal:
        updates["$set"]["failed_at"] = now
    else:
        delay = retry_delay_seconds(event["attempts"])
        if retry_after_seconds is not None:
            delay = max(1, min(int(retry_after_seconds), MAX_EMAIL_RETRY_SECONDS))
        updates["$set"]["available_at"] = now + timedelta(
            seconds=delay
        )
    result = await database["email_outbox"].update_one(
        {
            "event_key": event["event_key"],
            "status": "processing",
            "lease_token": event["lease_token"],
        },
        updates,
    )
    if result.modified_count != 1:
        return "lease_lost"
    return "failed" if terminal else "pending"


async def fail_exhausted_email_leases(
    database: AsyncDatabase[dict[str, Any]], *, now: datetime | None = None
) -> int:
    now = now or datetime.now(timezone.utc)
    result = await database["email_outbox"].update_many(
        {
            "status": {"$in": ["pending", "processing"]},
            "attempts": {"$gte": MAX_EMAIL_ATTEMPTS},
            "$or": [
                {"status": "pending"},
                {"lease_until": {"$lte": now}},
            ],
        },
        {
            "$set": {
                "status": "failed",
                "error_category": "max_attempts_exhausted",
                "failed_at": now,
            },
            "$unset": {"lease_token": "", "lease_until": ""},
        },
    )
    return result.modified_count


def content_from_event(settings: Settings, event: dict[str, Any]) -> EmailContent:
    if event.get("payload_encrypted"):
        key_id = event.get("encryption_key_id", DEFAULT_EMAIL_KEY_ID)
        if key_id != settings.email_payload_encryption_key_id:
            raise EmailPayloadEncryptionUnavailable
        encrypted_payload = event.get("encrypted_payload")
        if not isinstance(encrypted_payload, str):
            raise EmailPayloadError
        return decrypt_email_content(settings, encrypted_payload)
    if event.get("category") not in PLAINTEXT_EMAIL_CATEGORIES:
        raise EmailPayloadError
    payload = event.get("payload")
    if not isinstance(payload, dict):
        raise EmailPayloadError
    try:
        return EmailContent(
            subject=payload["subject"], text=payload["text"], html=payload["html"]
        )
    except (KeyError, TypeError) as error:
        raise EmailPayloadError from error


async def defer_email_for_configuration(
    database: AsyncDatabase[dict[str, Any]],
    event: dict[str, Any],
    error_category: str,
    *,
    now: datetime | None = None,
) -> bool:
    """Release a lease without consuming an attempt when decryption is unavailable."""
    now = now or datetime.now(timezone.utc)
    result = await database["email_outbox"].update_one(
        {
            "event_key": event["event_key"],
            "status": "processing",
            "lease_token": event["lease_token"],
        },
        {
            "$set": {
                "status": "pending",
                "available_at": now + timedelta(seconds=EMAIL_KEY_DEFER_SECONDS),
                "error_category": error_category,
            },
            "$inc": {"attempts": -1},
            "$unset": {"lease_token": "", "lease_until": ""},
        },
    )
    return result.modified_count == 1
