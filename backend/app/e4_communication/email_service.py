"""Safe, asynchronous Gmail SMTP delivery primitives."""

import asyncio
import logging
import re
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr

from app.config import Settings

_LOGGER = logging.getLogger(__name__)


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


class EmailMessageValidationError(Exception):
    """A recipient or message field is invalid before SMTP delivery."""


_LOCAL_PART = re.compile(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+\Z")
_DOMAIN_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")


def _valid_email_address(value: str) -> bool:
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
    domain_labels = domain.split(".")
    return len(domain_labels) >= 2 and all(
        _DOMAIN_LABEL.fullmatch(label) is not None for label in domain_labels
    )


def _validate_message_fields(
    settings: Settings, recipient: str, content: EmailContent
) -> None:
    if (
        not _valid_email_address(recipient)
        or not isinstance(content, EmailContent)
    ):
        raise EmailMessageValidationError
    sender = settings.smtp_email.get_secret_value().strip() if settings.smtp_email else ""
    if not _valid_email_address(sender):
        raise EmailMessageValidationError
    if (
        not isinstance(content.subject, str)
        or not content.subject.strip()
        or len(content.subject) > 255
        or "\r" in content.subject
        or "\n" in content.subject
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


def build_message(settings: Settings, recipient: str, content: EmailContent) -> EmailMessage:
    """Create a standards-compliant text+HTML message without exposing SMTP secrets."""
    _validate_message_fields(settings, recipient, content)
    message = EmailMessage()
    message["Subject"] = content.subject
    sender = settings.smtp_email.get_secret_value() if settings.smtp_email else ""
    message["From"] = formataddr(("CourtSide", sender))
    message["To"] = recipient
    message.set_content(content.text)
    message.add_alternative(content.html, subtype="html")
    return message


def _failure_category(error: BaseException) -> tuple[str, bool]:
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        response_codes = [
            response[0]
            for response in error.recipients.values()
            if isinstance(response, tuple) and response
        ]
        retryable = bool(response_codes) and all(400 <= code < 500 for code in response_codes)
        return "smtp_recipient_rejected", retryable
    if isinstance(error, smtplib.SMTPResponseException):
        code = getattr(error, "smtp_code", 0)
        retryable = 400 <= code < 500
        if isinstance(error, smtplib.SMTPAuthenticationError):
            return "smtp_authentication_failed", retryable
        if isinstance(error, smtplib.SMTPSenderRefused):
            return "smtp_sender_rejected", retryable
        return ("smtp_temporary_rejection", True) if retryable else ("smtp_permanent_rejection", False)
    if isinstance(error, (TimeoutError, OSError, smtplib.SMTPServerDisconnected)):
        return "smtp_connection_failed", True
    if isinstance(error, smtplib.SMTPException):
        return "smtp_delivery_failed", True
    return "smtp_delivery_failed", True


def _send_sync(settings: Settings, message: EmailMessage) -> None:
    assert settings.smtp_email is not None and settings.smtp_app_password is not None
    with smtplib.SMTP(
        settings.smtp_server,
        settings.smtp_port,
        timeout=settings.smtp_timeout_seconds,
    ) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(
            settings.smtp_email.get_secret_value(),
            settings.smtp_app_password.get_secret_value(),
        )
        refused = smtp.send_message(message)
        if refused:
            raise smtplib.SMTPRecipientsRefused(refused)


async def deliver_email(
    settings: Settings,
    recipient: str,
    content: EmailContent,
) -> DeliveryResult:
    """Send one message using STARTTLS without blocking the async event loop."""
    if not settings.smtp_configured:
        _LOGGER.warning("Email delivery unavailable: smtp_not_configured")
        return DeliveryResult(False, "smtp_not_configured", False)

    try:
        message = build_message(settings, recipient, content)
    except (EmailMessageValidationError, TypeError, ValueError, UnicodeError):
        _LOGGER.warning("Email delivery failed: category=invalid_email_message")
        return DeliveryResult(False, "invalid_email_message", False)
    try:
        await asyncio.to_thread(_send_sync, settings, message)
    except Exception as error:
        category, retryable = _failure_category(error)
        _LOGGER.warning("Email delivery failed: category=%s", category)
        return DeliveryResult(False, category, retryable)
    return DeliveryResult(True)
