"""Background delivery loop for the independent email outbox."""

import asyncio
import logging
from typing import Any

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
_BATCH_SIZE = 20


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
        try:
            content = content_from_event(settings, event)
        except EmailPayloadEncryptionUnavailable:
            if await defer_email_for_configuration(
                database, event, "email_payload_key_unavailable"
            ):
                _LOGGER.warning("Email event deferred: category=email_payload_key_unavailable")
            continue
        except EmailPayloadError:
            result = DeliveryResult(False, "email_payload_invalid", False)
        else:
            if client is None:
                result = await deliver_email(settings, event["recipient"], content)
            else:
                result = await deliver_email(
                    settings, event["recipient"], content, client=client
                )

        if result.accepted:
            if await finish_email_delivery(database, event):
                accepted_count += 1
        else:
            state = await fail_email_delivery(
                database,
                event,
                result.error_category or "email_delivery_failed",
                retryable=result.retryable,
                retry_after_seconds=result.retry_after_seconds,
            )
            if state == "lease_lost":
                _LOGGER.info("Email event completion skipped: lease_lost")
    return accepted_count


async def email_outbox_loop(
    database: AsyncDatabase[dict[str, Any]], settings: Settings
) -> None:
    """Run until cancelled, reusing one asynchronous Brevo HTTP client.

    Lease-token checks fence stale workers. Delivery is at-least-once: if Brevo accepted
    a message but the response was lost, lease recovery may cause a duplicate send.
    """
    if not settings.brevo_configured:
        _LOGGER.info("Email worker idle: email_provider_not_configured")
    async with httpx.AsyncClient(timeout=settings.brevo_timeout_seconds) as client:
        while True:
            try:
                await deliver_email_batch(database, settings, client=client)
            except PyMongoError:
                _LOGGER.warning("Email worker paused after database operation failure")
            except Exception:
                _LOGGER.warning("Email worker recovered from an internal processing failure")
            await asyncio.sleep(_POLL_SECONDS)
