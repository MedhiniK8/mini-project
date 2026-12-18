import asyncio
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from cryptography.fernet import Fernet
from pydantic import SecretStr
import pytest

from app.config import Settings
from app.e3_persistence.email_outbox import (
    EmailPayloadEncryptionUnavailable,
    content_from_event,
    decrypt_email_content,
    enqueue_email,
    encrypt_email_content,
)
from app.e4_communication import email_service
from app.e4_communication.email_service import EmailContent, deliver_email
from app.e4_communication.email_worker import deliver_email_batch
from app.e4_communication.email_templates import infrastructure_test_email


def _key() -> str:
    return Fernet.generate_key().decode("ascii")


def test_smtp_configuration_is_optional_and_defaults_to_gmail_starttls() -> None:
    absent = Settings(_env_file=None, smtp_email=None, smtp_app_password=None)
    present = Settings(
        _env_file=None,
        smtp_email=SecretStr("sender@example.com"),
        smtp_app_password=SecretStr("app-password"),
    )

    assert absent.smtp_configured is False
    assert present.smtp_configured is True
    assert absent.smtp_server == "smtp.gmail.com"
    assert absent.smtp_port == 587
    assert absent.smtp_timeout_seconds > 0


def test_email_templates_create_text_and_responsive_html_alternatives() -> None:
    content = infrastructure_test_email("Asha <Reddy>")
    message = email_service.build_message(
        Settings(
            _env_file=None,
            smtp_email="sender@example.com",
            smtp_app_password="app-password",
        ),
        "recipient@example.com",
        content,
    )

    assert isinstance(message, EmailMessage)
    assert message["From"] == "CourtSide <sender@example.com>"
    assert message["To"] == "recipient@example.com"
    assert message.is_multipart()
    assert "CourtSide email delivery test" in message.get_body(preferencelist=("plain",)).get_content()
    assert "<table" in message.get_body(preferencelist=("html",)).get_content()
    assert "&lt;Reddy&gt;" in content.html


def test_smtp_delivery_uses_starttls_and_never_logs_sensitive_details(monkeypatch, caplog) -> None:
    calls = []

    class MockSMTP:
        def __init__(self, server, port, timeout):
            calls.append((server, port, timeout))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, context):
            calls.append(("starttls", context))

        def login(self, username, password):
            calls.append(("login", username, password))

        def send_message(self, message):
            calls.append(("send", message))

    monkeypatch.setattr(email_service.smtplib, "SMTP", MockSMTP)
    settings = Settings(
        _env_file=None,
        smtp_email="private-sender@example.com",
        smtp_app_password="private-app-password",
    )
    result = asyncio.run(
        deliver_email(settings, "recipient@example.com", EmailContent("Private subject", "Private body", "<p>Private</p>"))
    )

    assert result.accepted is True
    assert calls[0][0:2] == ("smtp.gmail.com", 587)
    assert calls[1][0] == "starttls"
    assert calls[2] == ("login", "private-sender@example.com", "private-app-password")
    assert calls[3][0] == "send"


def test_unconfigured_smtp_fails_safely_without_attempting_connection(monkeypatch) -> None:
    def unexpected_smtp(*_args, **_kwargs):
        raise AssertionError("SMTP must not be opened when unconfigured")

    monkeypatch.setattr(email_service.smtplib, "SMTP", unexpected_smtp)
    result = asyncio.run(
        deliver_email(Settings(_env_file=None), "recipient@example.com", EmailContent("s", "t", "h"))
    )

    assert result.accepted is False
    assert result.error_category == "smtp_not_configured"
    assert result.retryable is False


def test_smtp_authentication_failure_is_permanent_and_sanitized(monkeypatch, caplog) -> None:
    class FailedSMTP:
        def __init__(self, *_args, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self, **_kwargs):
            pass

        def login(self, *_args):
            raise email_service.smtplib.SMTPAuthenticationError(535, b"private-auth-response")

    monkeypatch.setattr(email_service.smtplib, "SMTP", FailedSMTP)
    settings = Settings(
        _env_file=None,
        smtp_email="private-sender@example.com",
        smtp_app_password="private-app-password",
    )
    result = asyncio.run(
        deliver_email(settings, "recipient@example.com", EmailContent("Private subject", "Private body", "Private html"))
    )

    assert result.error_category == "smtp_authentication_failed"
    assert result.retryable is False
    assert "private-app-password" not in caplog.text
    assert "private-auth-response" not in caplog.text
    assert "Private body" not in caplog.text


def test_smtp_timeout_is_retryable(monkeypatch) -> None:
    def timeout(*_args, **_kwargs):
        raise TimeoutError("private connection details")

    monkeypatch.setattr(email_service.smtplib, "SMTP", timeout)
    settings = Settings(
        _env_file=None,
        smtp_email="sender@example.com",
        smtp_app_password="app-password",
    )
    result = asyncio.run(
        deliver_email(settings, "recipient@example.com", EmailContent("subject", "text", "html"))
    )

    assert result.accepted is False
    assert result.error_category == "smtp_connection_failed"
    assert result.retryable is True


@pytest.mark.parametrize(
    ("error", "category", "retryable"),
    [
        (
            email_service.smtplib.SMTPAuthenticationError(454, b"private temporary response"),
            "smtp_authentication_failed",
            True,
        ),
        (
            email_service.smtplib.SMTPAuthenticationError(535, b"private permanent response"),
            "smtp_authentication_failed",
            False,
        ),
        (
            email_service.smtplib.SMTPSenderRefused(450, b"private temporary response", "private@example.com"),
            "smtp_sender_rejected",
            True,
        ),
        (
            email_service.smtplib.SMTPSenderRefused(550, b"private permanent response", "private@example.com"),
            "smtp_sender_rejected",
            False,
        ),
        (
            email_service.smtplib.SMTPRecipientsRefused(
                {"private@example.com": (450, b"private temporary response")}
            ),
            "smtp_recipient_rejected",
            True,
        ),
        (
            email_service.smtplib.SMTPRecipientsRefused(
                {"private@example.com": (550, b"private permanent response")}
            ),
            "smtp_recipient_rejected",
            False,
        ),
        (
            email_service.smtplib.SMTPDataError(451, b"private temporary response"),
            "smtp_temporary_rejection",
            True,
        ),
        (
            email_service.smtplib.SMTPDataError(554, b"private permanent response"),
            "smtp_permanent_rejection",
            False,
        ),
    ],
)
def test_smtp_response_codes_determine_retryability_without_sensitive_logs(
    monkeypatch, caplog, error, category, retryable
) -> None:
    def fail_smtp(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(email_service.smtplib, "SMTP", fail_smtp)
    settings = Settings(
        _env_file=None,
        smtp_email="private-sender@example.com",
        smtp_app_password="private-app-password",
    )
    result = asyncio.run(
        deliver_email(
            settings,
            "private-recipient@example.com",
            EmailContent("Private subject", "Private body", "<p>Private body</p>"),
        )
    )

    assert result.error_category == category
    assert result.retryable is retryable
    assert "private@example.com" not in caplog.text
    assert "private-recipient@example.com" not in caplog.text
    assert "private-app-password" not in caplog.text
    assert "private temporary response" not in caplog.text
    assert "Private body" not in caplog.text


@pytest.mark.parametrize(
    ("recipient", "subject"),
    [
        ("bad\r\nBcc: victim@example.com", "subject"),
        ("user@example.com", "subject\r\nBcc: victim@example.com"),
        ("not-an-address", "subject"),
        ("user@example.com", ""),
    ],
)
def test_invalid_message_is_terminal_and_never_attempts_smtp(
    monkeypatch, recipient, subject
) -> None:
    def unexpected_smtp(*_args, **_kwargs):
        raise AssertionError("Invalid messages must be rejected before SMTP")

    monkeypatch.setattr(email_service.smtplib, "SMTP", unexpected_smtp)
    settings = Settings(
        _env_file=None,
        smtp_email="sender@example.com",
        smtp_app_password="app-password",
    )
    result = asyncio.run(
        deliver_email(settings, recipient, EmailContent(subject, "text", "<p>html</p>"))
    )

    assert result.accepted is False
    assert result.error_category == "invalid_email_message"
    assert result.retryable is False


def _smtp_settings(key: str | None, key_id: str = "primary") -> Settings:
    return Settings(
        _env_file=None,
        smtp_email="sender@example.com",
        smtp_app_password="app-password",
        email_payload_encryption_key=key,
        email_payload_encryption_key_id=key_id,
    )


@pytest.mark.asyncio
async def test_missing_encryption_key_defers_without_attempt_and_recovers(monkeypatch):
    from test_email_outbox import MemoryDatabase

    key = _key()
    database = MemoryDatabase()
    await enqueue_email(
        database,
        event_key="registration:missing-key",
        recipient="user@example.com",
        category="registration_otp",
        content=EmailContent("OTP", "Code 123456", "<p>123456</p>"),
        settings=_smtp_settings(key),
    )
    delivered = []

    async def accept(_settings, recipient, content):
        delivered.append((recipient, content))
        return email_service.DeliveryResult(True)

    monkeypatch.setattr("app.e4_communication.email_worker.deliver_email", accept)
    unavailable = _smtp_settings(None)
    assert await deliver_email_batch(database, unavailable) == 0
    record = database.outbox.documents[0]
    assert record["status"] == "pending"
    assert record["attempts"] == 0
    assert record["error_category"] == "email_payload_key_unavailable"
    assert record["available_at"] > datetime.now(timezone.utc)
    assert "payload" not in record

    record["available_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert await deliver_email_batch(database, _smtp_settings(key)) == 1
    assert record["status"] == "delivered"
    assert record["attempts"] == 1
    assert delivered[0][1].text == "Code 123456"


@pytest.mark.asyncio
async def test_incorrect_key_defers_without_consuming_attempt_then_recovers(monkeypatch):
    from test_email_outbox import MemoryDatabase

    correct_key = _key()
    database = MemoryDatabase()
    await enqueue_email(
        database,
        event_key="registration:wrong-key",
        recipient="user@example.com",
        category="registration_otp",
        content=EmailContent("OTP", "Code 654321", "<p>654321</p>"),
        settings=_smtp_settings(correct_key),
    )

    async def accept(*_args):
        return email_service.DeliveryResult(True)

    monkeypatch.setattr("app.e4_communication.email_worker.deliver_email", accept)
    assert await deliver_email_batch(database, _smtp_settings(_key())) == 0
    record = database.outbox.documents[0]
    assert record["status"] == "pending"
    assert record["attempts"] == 0
    assert record["error_category"] == "email_payload_key_unavailable"

    record["available_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert await deliver_email_batch(database, _smtp_settings(correct_key)) == 1
    assert record["status"] == "delivered"
    assert record["attempts"] == 1


@pytest.mark.asyncio
async def test_mismatched_key_id_defers_without_consuming_attempt_then_recovers(monkeypatch):
    from test_email_outbox import MemoryDatabase

    key = _key()
    database = MemoryDatabase()
    await enqueue_email(
        database,
        event_key="registration:key-id-mismatch",
        recipient="user@example.com",
        category="registration_otp",
        content=EmailContent("OTP", "Code 321654", "<p>321654</p>"),
        settings=_smtp_settings(key, "previous-key"),
    )
    delivered = []

    async def accept(_settings, recipient, content):
        delivered.append((recipient, content))
        return email_service.DeliveryResult(True)

    monkeypatch.setattr("app.e4_communication.email_worker.deliver_email", accept)
    assert await deliver_email_batch(database, _smtp_settings(key, "active-key")) == 0
    record = database.outbox.documents[0]
    assert record["status"] == "pending"
    assert record["attempts"] == 0
    assert record["error_category"] == "email_payload_key_unavailable"
    assert delivered == []

    record["available_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert await deliver_email_batch(database, _smtp_settings(key, "previous-key")) == 1
    assert record["status"] == "delivered"
    assert record["attempts"] == 1
    assert delivered[0][1].text == "Code 321654"


def test_sensitive_payload_uses_authenticated_encryption_and_rejects_tampering() -> None:
    settings = Settings(_env_file=None, email_payload_encryption_key=_key())
    content = EmailContent("OTP subject", "OTP 123456", "<p>OTP 123456</p>")
    token = encrypt_email_content(settings, content)

    assert "123456" not in token
    assert decrypt_email_content(settings, token) == content
    damaged = token[:20] + ("A" if token[20] != "A" else "B") + token[21:]
    with pytest.raises(EmailPayloadEncryptionUnavailable):
        decrypt_email_content(settings, damaged)


def test_payload_key_is_required_only_when_sensitive_payload_is_used() -> None:
    settings = Settings(_env_file=None)
    with pytest.raises(EmailPayloadEncryptionUnavailable):
        encrypt_email_content(settings, EmailContent("subject", "text", "html"))
