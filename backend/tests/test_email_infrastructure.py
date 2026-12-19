import json
from datetime import datetime, timedelta, timezone

import httpx
from cryptography.fernet import Fernet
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


def _provider_settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        brevo_api_key="private-test-api-key",
        brevo_sender_email="sender@example.com",
        brevo_sender_name="CourtSide",
        **overrides,
    )


def test_brevo_configuration_is_optional_and_validated() -> None:
    absent = Settings(_env_file=None)
    present = _provider_settings()
    assert absent.brevo_configured is False
    assert present.brevo_configured is True
    assert present.brevo_timeout_seconds > 0
    incomplete = Settings(
        _env_file=None,
        brevo_api_key="",
        brevo_sender_email="",
        brevo_sender_name="",
    )
    assert incomplete.brevo_configured is False
    with pytest.raises(ValueError):
        Settings(_env_file=None, brevo_timeout_seconds=0)
    with pytest.raises(ValueError):
        Settings(_env_file=None, brevo_timeout_seconds=float("inf"))
    with pytest.raises(ValueError):
        Settings(_env_file=None, brevo_api_key="key\nInjected: value")
    with pytest.raises(ValueError):
        Settings(_env_file=None, brevo_sender_name="invalid\nname")
    with pytest.raises(ValueError):
        Settings(_env_file=None, brevo_sender_email="bad@domain..com")


def test_email_templates_create_text_and_responsive_html_payload() -> None:
    content = infrastructure_test_email("Asha <Reddy>")
    payload = email_service.build_brevo_payload(_provider_settings(), "recipient@example.com", content)
    assert payload["sender"] == {"name": "CourtSide", "email": "sender@example.com"}
    assert payload["to"] == [{"email": "recipient@example.com"}]
    assert "CourtSide email delivery test" in payload["textContent"]
    assert "<table" in payload["htmlContent"]
    assert "&lt;Reddy&gt;" in payload["htmlContent"]


async def _deliver_with_response(status: int, *, headers=None, body="", idempotency_key=None):
    requests = []
    async def handler(request):
        requests.append(request)
        return httpx.Response(status, headers=headers, text=body, request=request)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await deliver_email(
        _provider_settings(),
        "recipient@example.com",
        EmailContent("Subject", "Text", "<p>HTML</p>"),
        client=client,
        idempotency_key=idempotency_key,
    )
    await client.aclose()
    return result, requests


@pytest.mark.asyncio
async def test_brevo_success_uses_https_api_key_header_and_payload_without_logging(caplog) -> None:
    caplog.set_level("INFO")
    caplog.set_level("INFO")
    result, requests = await _deliver_with_response(201)
    assert result.accepted is True
    request = requests[0]
    assert str(request.url) == email_service.BREVO_EMAIL_ENDPOINT
    assert request.headers["api-key"] == "private-test-api-key"
    payload = json.loads(request.content)
    assert payload["subject"] == "Subject"
    assert payload["textContent"] == "Text"
    assert payload["htmlContent"] == "<p>HTML</p>"
    assert "Brevo API request started" in caplog.text
    assert "Brevo API request accepted: status_code=201" in caplog.text
    assert "private-test-api-key" not in caplog.text
    assert "recipient@example.com" not in caplog.text


@pytest.mark.parametrize(("status", "category", "retryable"), [
    (400, "brevo_request_rejected", False),
    (401, "brevo_authentication_failed", False),
    (403, "brevo_authentication_failed", False),
    (408, "brevo_temporary_failure", True),
    (429, "brevo_rate_limited", True),
    (500, "brevo_temporary_failure", True),
])
@pytest.mark.asyncio
async def test_brevo_http_responses_are_classified(status, category, retryable, caplog) -> None:
    result, _ = await _deliver_with_response(status, headers={"Retry-After": "37"}, body="private response body")
    assert result.error_category == category
    assert result.retryable is retryable
    if status == 429:
        assert result.retry_after_seconds == 37
    assert "private response body" not in caplog.text


@pytest.mark.asyncio
async def test_brevo_network_failure_and_timeout_are_retryable_and_sanitized(caplog) -> None:
    async def fail(_request):
        raise httpx.ConnectError("private endpoint and key details")
    client = httpx.AsyncClient(transport=httpx.MockTransport(fail))
    result = await deliver_email(_provider_settings(), "recipient@example.com", EmailContent("S", "T", "H"), client=client)
    await client.aclose()
    assert result.error_category == "brevo_network_error"
    assert result.retryable is True
    assert "private endpoint" not in caplog.text


@pytest.mark.asyncio
async def test_brevo_read_timeout_is_retryable_and_sanitized(caplog) -> None:
    async def fail(request):
        raise httpx.ReadTimeout("private request details", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(fail))
    result = await deliver_email(
        _provider_settings(), "recipient@example.com", EmailContent("S", "T", "H"), client=client
    )
    await client.aclose()
    assert result.error_category == "brevo_timeout"
    assert result.retryable is True
    assert "private request details" not in caplog.text


@pytest.mark.asyncio
async def test_unconfigured_provider_does_not_make_request() -> None:
    called = False
    async def handler(_request):
        nonlocal called
        called = True
        return httpx.Response(201)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await deliver_email(Settings(_env_file=None), "recipient@example.com", EmailContent("S", "T", "H"), client=client)
    await client.aclose()
    assert result.error_category == "email_provider_not_configured"
    assert not called


@pytest.mark.parametrize(("recipient", "subject"), [
    ("bad\r\nBcc: victim@example.com", "subject"),
    ("not-an-address", "subject"),
    ("recipient@example.com", "subject\r\nBcc: victim@example.com"),
    ("recipient@example.com", ""),
])
@pytest.mark.asyncio
async def test_invalid_message_never_reaches_http_client(recipient, subject) -> None:
    called = False
    async def handler(_request):
        nonlocal called
        called = True
        return httpx.Response(201)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await deliver_email(_provider_settings(), recipient, EmailContent(subject, "text", "<p>html</p>"), client=client)
    await client.aclose()
    assert result.error_category == "invalid_email_message"
    assert result.retryable is False
    assert not called


@pytest.mark.asyncio
async def test_worker_retries_brevo_rate_limit_using_bounded_retry_after(caplog) -> None:
    caplog.set_level("INFO")
    caplog.set_level("INFO")
    from test_email_outbox import MemoryDatabase

    database = MemoryDatabase()
    settings = _brevo_settings(_key())
    await enqueue_email(
        database,
        event_key="worker:rate-limit",
        recipient="recipient@example.com",
        category="registration_otp",
        content=EmailContent("OTP", "Code 123456", "<p>Code 123456</p>"),
        settings=settings,
    )

    async def handler(request):
        return httpx.Response(
            429,
            headers={"Retry-After": "120"},
            text="private throttling response",
            request=request,
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert await deliver_email_batch(database, settings, client=client) == 0
    await client.aclose()

    event = database.outbox.documents[0]
    assert event["status"] == "pending"
    assert event["attempts"] == 1
    assert event["error_category"] == "brevo_rate_limited"
    assert event["available_at"] >= datetime.now(timezone.utc) + timedelta(seconds=119)
    assert "Email outbox event claimed: category=registration_otp" in caplog.text
    assert "Email delivery failed: category=brevo_rate_limited" in caplog.text
    assert "Email outbox event pending: category=brevo_rate_limited" in caplog.text
    assert "recipient@example.com" not in caplog.text
    assert "123456" not in caplog.text


@pytest.mark.asyncio
async def test_brevo_announcement_idempotency_replay_is_treated_as_already_accepted():
    key = "2d4f9a10-5dc0-5cf5-9f45-8417c550c433"
    result, requests = await _deliver_with_response(
        400,
        body='{"code":"duplicate_parameter","message":"Request already processed"}',
        idempotency_key=key,
    )
    assert result.accepted is True
    payload = json.loads(requests[0].content)
    assert payload["headers"] == {"IdempotencyKey": key}


@pytest.mark.asyncio
async def test_worker_logs_successful_delivery_without_sensitive_values(caplog) -> None:
    caplog.set_level("INFO")
    caplog.set_level("INFO")
    from test_email_outbox import MemoryDatabase

    database = MemoryDatabase()
    settings = _brevo_settings(_key())
    await enqueue_email(
        database,
        event_key="worker:successful-delivery",
        recipient="recipient@example.com",
        category="registration_otp",
        content=EmailContent("OTP", "Code 987654", "<p>Code 987654</p>"),
        settings=settings,
    )

    async def handler(request):
        return httpx.Response(201, request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert await deliver_email_batch(database, settings, client=client) == 1
    await client.aclose()

    event = database.outbox.documents[0]
    assert event["status"] == "delivered"
    assert "Email outbox event claimed: category=registration_otp" in caplog.text
    assert "Brevo API request started" in caplog.text
    assert "Email outbox event delivered: category=registration_otp" in caplog.text
    assert "recipient@example.com" not in caplog.text
    assert "987654" not in caplog.text

def _brevo_settings(key: str | None, key_id: str = "primary") -> Settings:
    return Settings(
        _env_file=None,
        brevo_api_key="test-api-key",
        brevo_sender_email="sender@example.com",
        brevo_sender_name="CourtSide",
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
        settings=_brevo_settings(key),
    )
    delivered = []

    async def accept(_settings, recipient, content):
        delivered.append((recipient, content))
        return email_service.DeliveryResult(True)

    monkeypatch.setattr("app.e4_communication.email_worker.deliver_email", accept)
    unavailable = _brevo_settings(None)
    assert await deliver_email_batch(database, unavailable) == 0
    record = database.outbox.documents[0]
    assert record["status"] == "pending"
    assert record["attempts"] == 0
    assert record["error_category"] == "email_payload_key_unavailable"
    assert record["available_at"] > datetime.now(timezone.utc)
    assert "payload" not in record

    record["available_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert await deliver_email_batch(database, _brevo_settings(key)) == 1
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
        settings=_brevo_settings(correct_key),
    )

    async def accept(*_args):
        return email_service.DeliveryResult(True)

    monkeypatch.setattr("app.e4_communication.email_worker.deliver_email", accept)
    assert await deliver_email_batch(database, _brevo_settings(_key())) == 0
    record = database.outbox.documents[0]
    assert record["status"] == "pending"
    assert record["attempts"] == 0
    assert record["error_category"] == "email_payload_key_unavailable"

    record["available_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert await deliver_email_batch(database, _brevo_settings(correct_key)) == 1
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
        settings=_brevo_settings(key, "previous-key"),
    )
    delivered = []

    async def accept(_settings, recipient, content):
        delivered.append((recipient, content))
        return email_service.DeliveryResult(True)

    monkeypatch.setattr("app.e4_communication.email_worker.deliver_email", accept)
    assert await deliver_email_batch(database, _brevo_settings(key, "active-key")) == 0
    record = database.outbox.documents[0]
    assert record["status"] == "pending"
    assert record["attempts"] == 0
    assert record["error_category"] == "email_payload_key_unavailable"
    assert delivered == []

    record["available_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert await deliver_email_batch(database, _brevo_settings(key, "previous-key")) == 1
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
