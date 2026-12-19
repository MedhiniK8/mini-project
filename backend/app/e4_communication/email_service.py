"""Safe asynchronous email delivery through the Brevo Transactional Email API."""

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import logging
import re
from uuid import UUID

import httpx

from app.config import Settings

_LOGGER = logging.getLogger(__name__)
BREVO_EMAIL_ENDPOINT = "https://api.brevo.com/v3/smtp/email"


@dataclass(frozen=True)
class EmailContent:
    subject: str
    text: str
    html: str


@dataclass(frozen=True)
class DeliveryResult:
    accepted: bool
    error_category: str | None = None
    retryable: bool = False
    retry_after_seconds: int | None = None


class EmailMessageValidationError(Exception):
    """A recipient, sender, or message field is invalid before the API call."""


_LOCAL_PART = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+\Z")
_DOMAIN_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")


def is_valid_email_address(value: str) -> bool:
    if not isinstance(value, str) or len(value) > 254 or value.count("@") != 1:
        return False
    local_part, domain = value.split("@")
    if not local_part or len(local_part) > 64 or len(domain) > 253:
        return False
    if any(ord(character) < 33 or ord(character) == 127 for character in value):
        return False
    local_parts = local_part.split(".")
    if any(not part or _LOCAL_PART.fullmatch(part) is None for part in local_parts):
        return False
    labels = domain.split(".")
    return len(labels) >= 2 and all(_DOMAIN_LABEL.fullmatch(label) for label in labels)


_valid_email_address = is_valid_email_address


def build_brevo_payload(
    settings: Settings,
    recipient: str,
    content: EmailContent,
    *,
    idempotency_key: str | None = None,
) -> dict[str, object]:
    """Build the Brevo API request body after validating every address and field."""
    if not settings.brevo_configured:
        raise EmailMessageValidationError
    if not _valid_email_address(recipient) or not isinstance(content, EmailContent):
        raise EmailMessageValidationError
    if not _valid_email_address(settings.brevo_sender_email or ""):
        raise EmailMessageValidationError
    sender_name = settings.brevo_sender_name or ""
    if (
        not sender_name.strip()
        or len(sender_name) > 100
        or any(ord(character) < 32 or ord(character) == 127 for character in sender_name)
    ):
        raise EmailMessageValidationError
    if (
        not isinstance(content.subject, str)
        or not content.subject.strip()
        or len(content.subject) > 255
        or any(character in content.subject for character in "\r\n")
        or any(ord(character) < 32 or ord(character) == 127 for character in content.subject)
        or not isinstance(content.text, str)
        or not content.text.strip()
        or "\x00" in content.text
        or not isinstance(content.html, str)
        or not content.html.strip()
        or "\x00" in content.html
    ):
        raise EmailMessageValidationError
    try:
        content.subject.encode("utf-8")
        content.text.encode("utf-8")
        content.html.encode("utf-8")
    except UnicodeEncodeError as error:
        raise EmailMessageValidationError from error

    payload: dict[str, object] = {
        "sender": {"name": sender_name, "email": settings.brevo_sender_email},
        "to": [{"email": recipient}],
        "subject": content.subject,
        "textContent": content.text,
        "htmlContent": content.html,
    }
    if idempotency_key is not None:
        try:
            if str(UUID(idempotency_key)) != idempotency_key:
                raise ValueError
        except (TypeError, ValueError, AttributeError) as error:
            raise EmailMessageValidationError from error
        payload["headers"] = {"IdempotencyKey": idempotency_key}
    return payload


def _retry_after_seconds(response: httpx.Response) -> int | None:
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(1, int(float(value)))
    except (TypeError, ValueError, OverflowError):
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(1, int((retry_at - datetime.now(timezone.utc)).total_seconds()))
        except (TypeError, ValueError, OverflowError):
            return None


async def _deliver_with_client(
    settings: Settings,
    recipient: str,
    content: EmailContent,
    client: httpx.AsyncClient,
    idempotency_key: str | None = None,
) -> DeliveryResult:
    if not settings.brevo_configured:
        _LOGGER.warning("Email delivery unavailable: category=email_provider_not_configured")
        return DeliveryResult(False, "email_provider_not_configured", False)
    try:
        payload = build_brevo_payload(
            settings, recipient, content, idempotency_key=idempotency_key
        )
    except (EmailMessageValidationError, TypeError, ValueError, UnicodeError):
        _LOGGER.warning("Email delivery failed: category=invalid_email_message")
        return DeliveryResult(False, "invalid_email_message", False)

    _LOGGER.info("Brevo API request started")
    try:
        response = await client.post(
            BREVO_EMAIL_ENDPOINT,
            headers={
                "api-key": settings.brevo_api_key.get_secret_value(),
                "accept": "application/json",
            },
            json=payload,
        )
    except httpx.TimeoutException:
        _LOGGER.warning("Email delivery failed: category=brevo_timeout")
        return DeliveryResult(False, "brevo_timeout", True)
    except httpx.NetworkError:
        _LOGGER.warning("Email delivery failed: category=brevo_network_error")
        return DeliveryResult(False, "brevo_network_error", True)
    except httpx.RequestError:
        _LOGGER.warning("Email delivery failed: category=brevo_request_error")
        return DeliveryResult(False, "brevo_request_error", True)

    if 200 <= response.status_code < 300:
        _LOGGER.info(
            "Brevo API request accepted: status_code=%s", response.status_code
        )
        return DeliveryResult(True)
    if idempotency_key is not None and response.status_code == 400:
        try:
            duplicate_request = response.json().get("code") == "duplicate_parameter"
        except (ValueError, AttributeError):
            duplicate_request = False
        if duplicate_request:
            _LOGGER.info("Brevo idempotency replay accepted")
            return DeliveryResult(True)
    if response.status_code == 429:
        _LOGGER.warning(
            "Email delivery failed: category=brevo_rate_limited status_code=%s",
            response.status_code,
        )
        return DeliveryResult(
            False,
            "brevo_rate_limited",
            True,
            _retry_after_seconds(response),
        )
    if response.status_code in {408, 425} or response.status_code >= 500:
        _LOGGER.warning(
            "Email delivery failed: category=brevo_temporary_failure status_code=%s",
            response.status_code,
        )
        return DeliveryResult(False, "brevo_temporary_failure", True)
    if response.status_code in {401, 403}:
        _LOGGER.warning(
            "Email delivery failed: category=brevo_authentication_failed status_code=%s",
            response.status_code,
        )
        return DeliveryResult(False, "brevo_authentication_failed", False)
    if 400 <= response.status_code < 500:
        _LOGGER.warning(
            "Email delivery failed: category=brevo_request_rejected status_code=%s",
            response.status_code,
        )
        return DeliveryResult(False, "brevo_request_rejected", False)

    _LOGGER.warning("Email delivery failed: category=brevo_unexpected_response")
    return DeliveryResult(False, "brevo_unexpected_response", False)


async def deliver_email(
    settings: Settings,
    recipient: str,
    content: EmailContent,
    *,
    client: httpx.AsyncClient | None = None,
    idempotency_key: str | None = None,
) -> DeliveryResult:
    """Submit an email through Brevo without blocking FastAPI's event loop."""
    if client is not None:
        return await _deliver_with_client(
            settings, recipient, content, client, idempotency_key
        )
    timeout = settings.brevo_timeout_seconds
    async with httpx.AsyncClient(timeout=timeout) as api_client:
        return await _deliver_with_client(
            settings, recipient, content, api_client, idempotency_key
        )
