"""Background delivery loop for the independent email outbox."""

import asyncio
import logging
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import httpx
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings
from app.e3_persistence.email_outbox import (
    EmailPayloadEncryptionUnavailable,
    EmailPayloadError,
    claim_email,
    content_from_event,
    defer_email_for_configuration,
    fail_email_delivery,
    fail_exhausted_email_leases,
    finish_email_delivery,
)
from app.e4_communication.email_service import DeliveryResult, deliver_email

_LOGGER = logging.getLogger(__name__)
_POLL_SECONDS = 1.0
_HEARTBEAT_SECONDS = 60.0
_BATCH_SIZE = 20
_SAFE_EVENT_CATEGORIES = frozenset(
    {
        "registration_otp",
        "infrastructure_test",
        "booking_confirmation",
        "booking_cancellation",
        "announcement_notification",
    }
)


async def deliver_email_batch(
    database: AsyncDatabase[dict[str, Any]],
    settings: Settings,
    *,
    limit: int = _BATCH_SIZE,
    client: httpx.AsyncClient | None = None,
) -> int:
    """Claim and process a bounded batch; return the number accepted by Brevo."""
    await fail_exhausted_email_leases(database)
    if not settings.brevo_configured:
        return 0

    accepted_count = 0
    for _ in range(limit):
        event = await claim_email(database)
        if event is None:
            break
        raw_category = event.get("category")
        event_category = (
            raw_category
            if isinstance(raw_category, str)
            and raw_category in _SAFE_EVENT_CATEGORIES
            else "other"
        )
        raw_attempt = event.get("attempts")
        attempt = raw_attempt if isinstance(raw_attempt, int) else "unknown"
        _LOGGER.info(
            "Email outbox event claimed: category=%s attempt=%s",
            event_category,
            attempt,
        )
        try:
            content = content_from_event(settings, event)
        except EmailPayloadEncryptionUnavailable:
            if await defer_email_for_configuration(
                database, event, "email_payload_key_unavailable"
            ):
                _LOGGER.warning("Email event deferred: category=email_payload_key_unavailable")
            continue
        except EmailPayloadError:
            _LOGGER.warning(
                "Email outbox event rejected: category=email_payload_invalid"
            )
            result = DeliveryResult(False, "email_payload_invalid", False)
        else:
            idempotency_key = (
                str(uuid5(NAMESPACE_URL, event["event_key"]))
                if event_category in {
                    "announcement_notification",
                    "booking_confirmation",
                    "booking_cancellation",
                }
                else None
            )
            delivery_options = (
                {"idempotency_key": idempotency_key}
                if idempotency_key is not None
                else {}
            )
            if client is None:
                result = await deliver_email(
                    settings,
                    event["recipient"],
                    content,
                    **delivery_options,
                )
            else:
                result = await deliver_email(
                    settings,
                    event["recipient"],
                    content,
                    client=client,
                    **delivery_options,
                )

        if result.accepted:
            if await finish_email_delivery(database, event):
                accepted_count += 1
                _LOGGER.info(
                    "Email outbox event delivered: category=%s attempt=%s",
                    event_category,
                    attempt,
                )
            else:
                _LOGGER.info("Email outbox event completion skipped: lease_lost")
        else:
            error_category = result.error_category or "email_delivery_failed"
            state = await fail_email_delivery(
                database,
                event,
                error_category,
                retryable=result.retryable,
                retry_after_seconds=result.retry_after_seconds,
            )
            if state == "lease_lost":
                _LOGGER.info("Email event completion skipped: lease_lost")
            else:
                _LOGGER.warning(
                    "Email outbox event %s: category=%s event_category=%s attempt=%s retryable=%s",
                    state,
                    error_category,
                    event_category,
                    attempt,
                    result.retryable,
                )
    return accepted_count


async def email_outbox_loop(
    database: AsyncDatabase[dict[str, Any]], settings: Settings
) -> None:
    """Run until cancelled, reusing one asynchronous Brevo HTTP client.

    Lease-token checks fence stale workers. Delivery is at-least-once: if Brevo accepted
    a message but the response was lost, lease recovery may cause a duplicate send.
    """
    provider_configured = settings.brevo_configured
    if not provider_configured:
        _LOGGER.warning("Email worker idle: category=email_provider_not_configured")
    _LOGGER.info(
        "Email worker started: provider_configured=%s poll_seconds=%s batch_size=%s",
        provider_configured,
        _POLL_SECONDS,
        _BATCH_SIZE,
    )
    try:
        async with httpx.AsyncClient(timeout=settings.brevo_timeout_seconds) as client:
            loop = asyncio.get_running_loop()
            last_heartbeat = loop.time()
            while True:
                try:
                    await deliver_email_batch(database, settings, client=client)
                except PyMongoError as error:
                    mongo_code = getattr(error, "code", None)
                    if not isinstance(mongo_code, int):
                        mongo_code = None
                    _LOGGER.warning(
                        "Email worker poll failed: category=mongodb_operation_failed "
                        "error_type=%s mongo_code=%s",
                        type(error).__name__,
                        mongo_code,
                    )
                except Exception as error:
                    _LOGGER.warning(
                        "Email worker poll failed: category=internal_processing_error "
                        "error_type=%s",
                        type(error).__name__,
                    )
                now = loop.time()
                if now - last_heartbeat >= _HEARTBEAT_SECONDS:
                    _LOGGER.info(
                        "Email worker heartbeat: state=running provider_configured=%s",
                        provider_configured,
                    )
                    last_heartbeat = now
                await asyncio.sleep(_POLL_SECONDS)
    except asyncio.CancelledError:
        _LOGGER.info("Email worker stopped: reason=shutdown")
        raise
    except Exception as error:
        _LOGGER.error(
            "Email worker exited: category=worker_lifecycle_error error_type=%s",
            type(error).__name__,
        )
        raise
