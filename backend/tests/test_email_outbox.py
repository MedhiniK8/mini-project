from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import NAMESPACE_URL, uuid5

import asyncio
import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.e3_persistence.email_outbox import (
    MAX_EMAIL_ATTEMPTS,
    EmailPayloadEncryptionUnavailable,
    claim_email,
    content_from_event,
    enqueue_email,
    fail_email_delivery,
    fail_exhausted_email_leases,
    finish_email_delivery,
    retry_delay_seconds,
)
from app.e4_communication.email_service import EmailContent


def _settings(key: str | None = None) -> Settings:
    return Settings(
        _env_file=None,
        email_payload_encryption_key=key or Fernet.generate_key().decode("ascii"),
    )


def _matches(document: dict, query: dict) -> bool:
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(document, clause) for clause in expected):
                return False
        elif isinstance(expected, dict):
            value = document.get(key)
            if "$lt" in expected and not value < expected["$lt"]:
                return False
            if "$lte" in expected and not value <= expected["$lte"]:
                return False
            if "$gte" in expected and not value >= expected["$gte"]:
                return False
            if "$in" in expected and value not in expected["$in"]:
                return False
        elif document.get(key) != expected:
            return False
    return True


class MemoryOutbox:
    def __init__(self):
        self.documents = []

    async def insert_one(self, document, **_kwargs):
        if any(item["event_key"] == document["event_key"] for item in self.documents):
            raise DuplicateKeyError("duplicate event key")
        self.documents.append(deepcopy(document))

    async def find_one_and_update(self, query, update, **_kwargs):
        matches = [item for item in self.documents if _matches(item, query)]
        matches.sort(key=lambda item: (item.get("available_at"), item["created_at"]))
        if not matches:
            return None
        document = matches[0]
        document.update(deepcopy(update.get("$set", {})))
        for key, amount in update.get("$inc", {}).items():
            document[key] = document.get(key, 0) + amount
        return deepcopy(document)

    async def update_one(self, query, update, **_kwargs):
        from types import SimpleNamespace

        for document in self.documents:
            if _matches(document, query):
                document.update(deepcopy(update.get("$set", {})))
                for key, amount in update.get("$inc", {}).items():
                    document[key] = document.get(key, 0) + amount
                for key in update.get("$unset", {}):
                    document.pop(key, None)
                return SimpleNamespace(modified_count=1)
        return SimpleNamespace(modified_count=0)

    async def update_many(self, query, update, **_kwargs):
        from types import SimpleNamespace

        changed = 0
        for document in self.documents:
            if _matches(document, query):
                document.update(deepcopy(update.get("$set", {})))
                for key in update.get("$unset", {}):
                    document.pop(key, None)
                changed += 1
        return SimpleNamespace(modified_count=changed)


class MemoryDatabase:
    def __init__(self):
        self.outbox = MemoryOutbox()

    def __getitem__(self, name):
        assert name == "email_outbox"
        return self.outbox


@pytest.mark.asyncio
async def test_outbox_default_encrypts_content_and_deduplicates_event():
    database = MemoryDatabase()
    settings = _settings()
    content = EmailContent("OTP", "Code 004215", "<p>Code 004215</p>")

    first = await enqueue_email(
        database,
        event_key="registration:challenge-1",
        recipient="user@example.com",
        category="registration_otp",
        content=content,
        settings=settings,
    )
    duplicate = await enqueue_email(
        database,
        event_key="registration:challenge-1",
        recipient="user@example.com",
        category="registration_otp",
        content=content,
        settings=settings,
    )

    record = database.outbox.documents[0]
    assert first is True
    assert duplicate is False
    assert len(database.outbox.documents) == 1
    assert record["recipient"] == "user@example.com"
    assert record["status"] == "pending"
    assert "payload" not in record
    assert "004215" not in record["encrypted_payload"]
    assert content_from_event(settings, record) == content


@pytest.mark.asyncio
async def test_sensitive_category_cannot_use_the_plaintext_exception():
    database = MemoryDatabase()
    with pytest.raises(ValueError):
        await enqueue_email(
            database,
            event_key="registration:challenge-2",
            recipient="user@example.com",
            category="registration_otp",
            content=EmailContent("OTP", "Code 778811", "<p>778811</p>"),
            settings=_settings(),
            non_sensitive=True,
        )
    assert database.outbox.documents == []


@pytest.mark.asyncio
async def test_missing_key_never_falls_back_to_plaintext_storage():
    database = MemoryDatabase()
    with pytest.raises(EmailPayloadEncryptionUnavailable):
        await enqueue_email(
            database,
            event_key="registration:no-key",
            recipient="user@example.com",
            category="registration_otp",
            content=EmailContent("OTP", "Code 112233", "<p>112233</p>"),
            settings=Settings(_env_file=None),
        )
    assert database.outbox.documents == []


@pytest.mark.asyncio
async def test_plaintext_exception_is_limited_to_infrastructure_test_category():
    database = MemoryDatabase()
    await enqueue_email(
        database,
        event_key="test:infrastructure",
        recipient="test@example.com",
        category="infrastructure_test",
        content=EmailContent("Test", "Safe test message", "<p>Safe test message</p>"),
        settings=_settings(),
        non_sensitive=True,
    )
    event = database.outbox.documents[0]
    assert event["payload_encrypted"] is False
    assert event["payload"]["text"] == "Safe test message"
    assert content_from_event(_settings(), event) == EmailContent(
        "Test", "Safe test message", "<p>Safe test message</p>"
    )


@pytest.mark.parametrize(
    "category",
    [
        "registration_otp",
        "forgot_password_otp",
        "change_password_otp",
        "booking_confirmation",
        "booking_cancellation",
        "other",
    ],
)
def test_plaintext_payload_is_rejected_for_non_allowlisted_categories(category):
    event = {
        "category": category,
        "payload_encrypted": False,
        "payload": {
            "subject": "Sensitive subject",
            "text": "Sensitive body",
            "html": "<p>Sensitive body</p>",
        },
    }

    from app.e3_persistence.email_outbox import EmailPayloadError

    with pytest.raises(EmailPayloadError):
        content_from_event(_settings(), event)


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["registration_otp", "booking_confirmation"])
async def test_rejected_plaintext_event_never_reaches_email_delivery(category, monkeypatch):
    from app.e4_communication import email_worker

    database = MemoryDatabase()
    database.outbox.documents.append(
        {
            "_id": ObjectId(),
            "event_key": f"plaintext:{category}",
            "recipient": "user@example.com",
            "category": category,
            "payload_encrypted": False,
            "payload": {
                "subject": "Private subject",
                "text": "Private content",
                "html": "<p>Private content</p>",
            },
            "status": "pending",
            "attempts": 0,
            "created_at": datetime.now(timezone.utc),
            "available_at": datetime.now(timezone.utc),
        }
    )
    delivery_calls = []

    async def unexpected_delivery(*args):
        delivery_calls.append(args)
        raise AssertionError("Rejected plaintext payload must not reach delivery")

    monkeypatch.setattr(email_worker, "deliver_email", unexpected_delivery)
    settings = Settings(
        _env_file=None,
        brevo_sender_email="sender@example.com",
        brevo_api_key="test-api-key",
        brevo_sender_name="CourtSide",
        email_payload_encryption_key=Fernet.generate_key().decode("ascii"),
    )

    assert await email_worker.deliver_email_batch(database, settings) == 0
    record = database.outbox.documents[0]
    assert delivery_calls == []
    assert record["status"] == "failed"
    assert record["error_category"] == "email_payload_invalid"


@pytest.mark.asyncio
async def test_outbox_atomic_claim_is_exclusive_and_expired_lease_is_recovered():
    database = MemoryDatabase()
    await enqueue_email(
        database,
        event_key="test:event-1",
        recipient="user@example.com",
        category="test",
        content=EmailContent("subject", "text", "html"),
        settings=_settings(),
    )
    now = datetime.now(timezone.utc) + timedelta(seconds=1)

    claims = await asyncio.gather(
        claim_email(database, now=now),
        claim_email(database, now=now),
    )
    claimed = [event for event in claims if event is not None]
    assert len(claimed) == 1
    assert await claim_email(database, now=now) is None

    recovered = await claim_email(database, now=now + timedelta(seconds=121))
    assert recovered is not None
    assert recovered["attempts"] == 2
    assert recovered["lease_token"] != claimed[0]["lease_token"]

    assert await finish_email_delivery(database, claimed[0]) is False
    assert await finish_email_delivery(database, recovered) is True
    assert database.outbox.documents[0]["status"] == "delivered"


@pytest.mark.asyncio
async def test_email_outbox_retries_with_bounded_backoff_then_fails_terminally():
    database = MemoryDatabase()
    await enqueue_email(
        database,
        event_key="test:event-retry",
        recipient="user@example.com",
        category="test",
        content=EmailContent("subject", "text", "html"),
        settings=_settings(),
    )
    now = datetime.now(timezone.utc) + timedelta(seconds=1)

    assert retry_delay_seconds(1) == 1
    assert retry_delay_seconds(2) == 2
    assert retry_delay_seconds(99) <= 300
    for attempt in range(1, MAX_EMAIL_ATTEMPTS + 1):
        event = await claim_email(database, now=now)
        assert event is not None
        state = await fail_email_delivery(
            database,
            event,
            "brevo_network_error",
            retryable=True,
            now=now,
        )
        now += timedelta(seconds=400)
        assert state == ("failed" if attempt == MAX_EMAIL_ATTEMPTS else "pending")

    assert database.outbox.documents[0]["status"] == "failed"
    assert database.outbox.documents[0]["error_category"] == "brevo_network_error"
    assert database.outbox.documents[0]["attempts"] == MAX_EMAIL_ATTEMPTS


@pytest.mark.asyncio
async def test_exhausted_crashed_lease_is_marked_failed_after_expiry():
    database = MemoryDatabase()
    await enqueue_email(
        database,
        event_key="test:event-crashed",
        recipient="user@example.com",
        category="test",
        content=EmailContent("subject", "text", "html"),
        settings=_settings(),
    )
    now = datetime.now(timezone.utc) + timedelta(seconds=1)
    event = None
    for attempt in range(MAX_EMAIL_ATTEMPTS):
        event = await claim_email(database, now=now)
        assert event is not None
        if attempt < MAX_EMAIL_ATTEMPTS - 1:
            await fail_email_delivery(database, event, "brevo_network_error", retryable=True, now=now)
            now += timedelta(seconds=400)
    assert event is not None
    assert database.outbox.documents[0]["status"] == "processing"

    recovered = await fail_exhausted_email_leases(
        database, now=now + timedelta(seconds=121)
    )
    assert recovered == 1
    assert database.outbox.documents[0]["status"] == "failed"
    assert database.outbox.documents[0]["error_category"] == "max_attempts_exhausted"


@pytest.mark.asyncio
async def test_worker_cancellation_leaves_lease_recoverable_and_stale_owner_fenced(monkeypatch):
    from app.e4_communication import email_worker
    from app.e4_communication.email_service import DeliveryResult

    database = MemoryDatabase()
    settings = Settings(
        _env_file=None,
        brevo_sender_email="sender@example.com",
        brevo_api_key="test-api-key",
        brevo_sender_name="CourtSide",
        email_payload_encryption_key=Fernet.generate_key().decode("ascii"),
    )
    await enqueue_email(
        database,
        event_key="test:cancelled-delivery",
        recipient="user@example.com",
        category="test",
        content=EmailContent("subject", "text", "html"),
        settings=settings,
    )
    delivery_started = asyncio.Event()

    async def wait_for_provider(*_args):
        delivery_started.set()
        await asyncio.Event().wait()
        return DeliveryResult(True)

    monkeypatch.setattr(email_worker, "deliver_email", wait_for_provider)
    task = asyncio.create_task(email_worker.deliver_email_batch(database, settings))
    await delivery_started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    stale_claim = dict(database.outbox.documents[0])
    assert stale_claim["status"] == "processing"
    assert stale_claim["attempts"] == 1
    assert await claim_email(
        database,
        now=stale_claim["lease_until"] + timedelta(seconds=1),
    ) is not None
    assert await finish_email_delivery(database, stale_claim) is False


def test_tampered_queued_sensitive_content_is_rejected():
    settings = _settings()
    content = EmailContent("subject", "secret", "<p>secret</p>")
    from app.e3_persistence.email_outbox import encrypt_email_content

    token = encrypt_email_content(settings, content)
    event = {"payload_encrypted": True, "encrypted_payload": token[:-1] + ("A" if token[-1] != "A" else "B")}

    from app.e3_persistence.email_outbox import EmailPayloadEncryptionUnavailable

    with pytest.raises(EmailPayloadEncryptionUnavailable):
        content_from_event(settings, event)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "category,event_key",
    [
        ("booking_confirmation", "booking-confirmation:booking-123"),
        ("booking_cancellation", "booking-cancellation:booking-123"),
    ],
)
async def test_booking_email_worker_retry_reuses_provider_idempotency_key(
    monkeypatch, category, event_key
):
    from app.e4_communication import email_worker
    from app.e4_communication.email_service import DeliveryResult

    database = MemoryDatabase()
    key = Fernet.generate_key().decode("ascii")
    settings = Settings(
        _env_file=None,
        brevo_sender_email="sender@example.com",
        brevo_api_key="test-api-key",
        brevo_sender_name="CourtSide",
        email_payload_encryption_key=key,
    )
    await enqueue_email(
        database,
        event_key=event_key,
        recipient="student@example.com",
        category=category,
        content=EmailContent("Booking update", "Message", "<p>Message</p>"),
        settings=settings,
    )
    results = iter(
        [
            DeliveryResult(False, "brevo_timeout", True),
            DeliveryResult(True),
        ]
    )
    provider_keys = []

    async def deliver(_settings, _recipient, _content, **kwargs):
        provider_keys.append(kwargs["idempotency_key"])
        return next(results)

    monkeypatch.setattr(email_worker, "deliver_email", deliver)
    assert await email_worker.deliver_email_batch(database, settings) == 0
    event = database.outbox.documents[0]
    assert event["status"] == "pending"
    event["available_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)

    assert await email_worker.deliver_email_batch(database, settings) == 1
    assert provider_keys == [str(uuid5(NAMESPACE_URL, event_key))] * 2
    assert event["status"] == "delivered"
