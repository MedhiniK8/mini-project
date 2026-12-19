from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.e3_persistence.announcement_email_campaigns import (
    materialize_due_announcement_campaigns,
    process_announcement_email_batch,
    process_one_announcement_email_campaign,
)
from app.e3_persistence.announcements import create_announcement, update_announcement
from app.e3_persistence.email_outbox import content_from_event
from app.e3_persistence.email_outbox import enqueue_email
from app.e4_communication import email_worker
from app.e4_communication.email_service import DeliveryResult, EmailContent, build_brevo_payload


def _matches(document, query):
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(document, alternative) for alternative in expected):
                return False
            continue
        actual = document.get(key)
        if isinstance(expected, dict):
            if "$ne" in expected and actual == expected["$ne"]:
                return False
            if "$lte" in expected and (actual is None or actual > expected["$lte"]):
                return False
            if "$gt" in expected and (actual is None or actual <= expected["$gt"]):
                return False
            if "$gte" in expected and (actual is None or actual < expected["$gte"]):
                return False
            if "$exists" in expected and ((key in document) != expected["$exists"]):
                return False
        elif actual != expected:
            return False
    return True


class Cursor:
    def __init__(self, documents):
        self.documents = documents
        self.limit_count = None

    def sort(self, field, direction):
        self.documents.sort(key=lambda item: item.get(field), reverse=direction < 0)
        return self

    def limit(self, count):
        self.limit_count = count
        return self

    async def to_list(self, *, length):
        return deepcopy(self.documents[: min(length, self.limit_count or length)])


class Collection:
    def __init__(self, documents=None, unique_key=None):
        self.documents = documents or []
        self.unique_key = unique_key
        self.fail_insert = False

    def find(self, query):
        return Cursor([document for document in self.documents if _matches(document, query)])

    async def find_one(self, query):
        document = next((item for item in self.documents if _matches(item, query)), None)
        return deepcopy(document)

    async def insert_one(self, document, **_kwargs):
        if self.fail_insert:
            raise RuntimeError("insertion failed")
        if self.unique_key and any(
            item.get(self.unique_key) == document.get(self.unique_key)
            for item in self.documents
        ):
            raise DuplicateKeyError("duplicate key")
        self.documents.append(deepcopy(document))
        return SimpleNamespace(inserted_id=document.get("_id"))

    async def update_one(self, query, update, *, upsert=False, **_kwargs):
        for document in self.documents:
            if _matches(document, query):
                document.update(deepcopy(update.get("$set", {})))
                if "$setOnInsert" in update:
                    pass
                for key in update.get("$unset", {}):
                    document.pop(key, None)
                for key, value in update.get("$inc", {}).items():
                    document[key] = document.get(key, 0) + value
                return SimpleNamespace(modified_count=1, matched_count=1, upserted_id=None)
        if upsert:
            inserted = deepcopy(update.get("$setOnInsert", {}))
            if self.unique_key and any(
                item.get(self.unique_key) == inserted.get(self.unique_key)
                for item in self.documents
            ):
                raise DuplicateKeyError("duplicate key")
            inserted.update(deepcopy(update.get("$set", {})))
            self.documents.append(inserted)
            return SimpleNamespace(modified_count=0, matched_count=0, upserted_id=inserted.get("_id", ObjectId()))
        return SimpleNamespace(modified_count=0, matched_count=0, upserted_id=None)

    async def find_one_and_update(self, query, update, **_kwargs):
        matches = [item for item in self.documents if _matches(item, query)]
        matches.sort(key=lambda item: (item.get("available_at", datetime.min.replace(tzinfo=timezone.utc)), item.get("created_at", datetime.min.replace(tzinfo=timezone.utc))))
        if not matches:
            return None
        document = matches[0]
        document.update(deepcopy(update.get("$set", {})))
        for key, value in update.get("$inc", {}).items():
            document[key] = document.get(key, 0) + value
        return deepcopy(document)

    async def update_many(self, query, update, **_kwargs):
        changed = 0
        for document in self.documents:
            if _matches(document, query):
                document.update(deepcopy(update.get("$set", {})))
                for key in update.get("$unset", {}):
                    document.pop(key, None)
                changed += 1
        return SimpleNamespace(modified_count=changed)


class Database:
    def __init__(self, announcements=None, users=None, admins=None):
        self.collections = {
            "announcements": Collection(announcements),
            "announcement_email_campaigns": Collection(unique_key="announcement_id"),
            "email_outbox": Collection(unique_key="event_key"),
            "users": Collection(users),
            "admins": Collection(admins),
        }

    def __getitem__(self, name):
        return self.collections[name]


def _settings():
    return Settings(
        _env_file=None,
        frontend_origin="https://mini-project-tan-nine.vercel.app",
        email_payload_encryption_key=Fernet.generate_key().decode("ascii"),
        email_payload_encryption_key_id="test-key",
    )


@pytest.mark.asyncio
async def test_announcement_campaign_queues_each_valid_prepublication_student_and_admin_once():
    now = datetime.now(timezone.utc)
    announcement = {
        "announcement_id": "announcement-1",
        "title": "Court hours",
        "content": "Courts close early Friday.",
        "status": "active",
        "published_at": now - timedelta(seconds=1),
        "start_at": now - timedelta(seconds=1),
        "end_at": now + timedelta(days=2),
        "email_notifications_pending": True,
    }
    users = [
        {"_id": ObjectId(), "email": "student1@example.com", "created_at": now - timedelta(days=5)},
        {"_id": ObjectId(), "email": "student2@example.com", "created_at": now - timedelta(days=1)},
        {"_id": ObjectId(), "email": "invalid", "created_at": now - timedelta(days=1)},
        {"_id": ObjectId(), "created_at": now - timedelta(days=1)},
        {"_id": ObjectId(), "email": "later@example.com", "created_at": now + timedelta(seconds=1)},
    ]
    admins = [
        {"_id": ObjectId(), "email": "admin@example.com", "created_at": now - timedelta(days=10)},
        {"_id": ObjectId(), "email": "deleted@example.com", "deleted": True, "created_at": now - timedelta(days=3)},
    ]
    database = Database([announcement], users, admins)
    settings = _settings()

    assert await process_announcement_email_batch(database, settings) > 0
    events = database["email_outbox"].documents
    assert {event["recipient"] for event in events} == {
        "student1@example.com", "student2@example.com", "admin@example.com"
    }
    assert all(event["category"] == "announcement_notification" for event in events)
    assert all(event["payload_encrypted"] is True for event in events)
    decoded = [content_from_event(settings, event) for event in events]
    assert all("Court hours" in email.subject and "Friday" in email.text for email in decoded)
    assert all("https://mini-project-tan-nine.vercel.app/announcements?selected=announcement-1" in email.text for email in decoded)

    await process_announcement_email_batch(database, settings)
    assert len(database["email_outbox"].documents) == 3
    assert database["announcement_email_campaigns"].documents[0]["status"] == "completed"


@pytest.mark.asyncio
async def test_scheduled_publication_waits_until_published_at_and_drafts_are_ignored():
    published_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    scheduled = {
        "announcement_id": "scheduled",
        "title": "Scheduled update",
        "content": "Later update.",
        "status": "active",
        "published_at": published_at,
        "start_at": published_at,
        "end_at": published_at + timedelta(days=1),
        "email_notifications_pending": True,
    }
    draft = {**scheduled, "announcement_id": "draft", "status": "draft"}
    database = Database([scheduled, draft], users=[{
        "_id": ObjectId(), "email": "student@example.com", "created_at": published_at - timedelta(days=1),
    }])
    settings = _settings()

    assert await materialize_due_announcement_campaigns(
        database, settings, now=published_at - timedelta(seconds=1)
    ) == 0
    assert database["announcement_email_campaigns"].documents == []
    assert await materialize_due_announcement_campaigns(database, settings, now=published_at) == 1
    assert await process_one_announcement_email_campaign(database, settings, now=published_at)
    assert [event["recipient"] for event in database["email_outbox"].documents] == ["student@example.com"]
    assert not any(campaign["announcement_id"] == "draft" for campaign in database["announcement_email_campaigns"].documents)


@pytest.mark.asyncio
async def test_failed_publication_creates_no_campaign_and_ordinary_edit_does_not_requeue_email():
    now = datetime.now(timezone.utc)
    database = Database()
    database["announcements"].fail_insert = True
    with pytest.raises(RuntimeError):
        await create_announcement(database, ObjectId(), "Failed", now, now + timedelta(days=1))
    assert await materialize_due_announcement_campaigns(database, _settings()) == 0

    persisted = {
        "announcement_id": "already-published",
        "title": "Existing title",
        "content": "Original content",
        "status": "active",
        "published_at": now - timedelta(days=1),
        "expires_at": now + timedelta(days=6),
        "start_at": now - timedelta(days=1),
        "end_at": now + timedelta(days=1),
        "created_by_user_id": ObjectId(),
        "email_notifications_pending": False,
    }
    database["announcements"].fail_insert = False
    database["announcements"].documents.append(persisted)
    await update_announcement(
        database,
        "already-published",
        persisted["created_by_user_id"],
        "Edited content",
        now - timedelta(hours=2),
        now + timedelta(days=1),
    )
    assert persisted["email_notifications_pending"] is False
    assert await materialize_due_announcement_campaigns(database, _settings()) == 0


def test_brevo_request_uses_stable_provider_idempotency_key_for_announcement():
    key = str(uuid5(NAMESPACE_URL, "announcement:announcement-1:student:user-1"))
    payload = build_brevo_payload(
        Settings(
            _env_file=None,
            brevo_api_key="test-key",
            brevo_sender_email="sender@example.com",
            brevo_sender_name="CourtSide",
        ),
        "student@example.com",
        EmailContent("Published update", "Text", "<p>Text</p>"),
        idempotency_key=key,
    )
    assert payload["headers"] == {"IdempotencyKey": key}


@pytest.mark.asyncio
async def test_outbox_announcement_delivery_reuses_stable_brevo_idempotency_key(monkeypatch):
    now = datetime.now(timezone.utc)
    database = Database()
    settings = _settings()
    event_key = "announcement:announcement-1:student:user-1"
    await enqueue_email(
        database,
        event_key=event_key,
        recipient="student@example.com",
        category="announcement_notification",
        content=EmailContent("Update", "Text", "<p>Text</p>"),
        settings=settings,
    )
    calls = []

    async def accept(_settings, _recipient, _content, **kwargs):
        calls.append(kwargs.get("idempotency_key"))
        return DeliveryResult(True)

    monkeypatch.setattr(email_worker, "deliver_email", accept)
    provider_settings = Settings(
        _env_file=None,
        brevo_api_key="test-key",
        brevo_sender_email="sender@example.com",
        brevo_sender_name="CourtSide",
        email_payload_encryption_key=settings.email_payload_encryption_key,
        email_payload_encryption_key_id="test-key",
    )
    assert await email_worker.deliver_email_batch(database, provider_settings) == 1
    assert calls == [str(uuid5(NAMESPACE_URL, event_key))]
    assert database["email_outbox"].documents[0]["status"] == "delivered"
