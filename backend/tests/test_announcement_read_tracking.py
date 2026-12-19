from datetime import datetime, timedelta, timezone
from contextlib import suppress
from types import SimpleNamespace
from typing import Any

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from app.config import Settings
from app.e3_persistence import announcements as announcement_persistence
from app.e3_persistence.announcements import (
    cleanup_expired_announcements,
    list_event_visible_announcements,
    list_event_visible_announcements_for_account,
    list_public_event_visible_announcements,
    list_public_recent_announcements,
    list_recent_announcements,
    list_recent_announcements_for_account,
    mark_all_recent_announcements_read,
    mark_announcement_read,
    create_announcement,
    update_announcement,
)
from app.e3_persistence.mongo import get_database
from app.e4_communication.admin_routes import require_admin
from app.e4_communication import announcement_routes
from app.e4_communication.announcement_routes import require_announcement_account
from app.main import _announcement_cleanup_loop, create_app


def _matches(document: dict[str, Any], query: dict[str, Any]) -> bool:
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(document, alternative) for alternative in expected):
                return False
            continue
        if key == "$and":
            if not all(_matches(document, clause) for clause in expected):
                return False
            continue
        actual = document.get(key)
        if isinstance(expected, dict):
            if "$ne" in expected and actual == expected["$ne"]:
                return False
            if "$gte" in expected and (actual is None or actual < expected["$gte"]):
                return False
            if "$gt" in expected and (actual is None or actual <= expected["$gt"]):
                return False
            if "$lte" in expected and (actual is None or actual > expected["$lte"]):
                return False
            if "$lt" in expected and (actual is None or actual >= expected["$lt"]):
                return False
            if "$in" in expected and actual not in expected["$in"]:
                return False
            if "$exists" in expected and ((key in document) != expected["$exists"]):
                return False
        elif actual != expected:
            return False
    return True


class Cursor:
    def __init__(self, documents):
        self.documents = documents

    def sort(self, field, direction):
        self.documents.sort(key=lambda item: item.get(field), reverse=direction < 0)
        return self

    def __aiter__(self):
        async def iterate():
            for item in self.documents:
                yield item
        return iterate()

    async def to_list(self, *, length):
        return self.documents[:length]


class Collection:
    def __init__(self, documents=None):
        self.documents = documents or []

    def find(self, query=None):
        return Cursor([item for item in self.documents if _matches(item, query or {})])

    async def find_one(self, query):
        return next((item for item in self.documents if _matches(item, query)), None)

    async def insert_one(self, document):
        self.documents.append(document)

    async def update_one(self, query, update, *, upsert=False):
        existing = await self.find_one(query)
        if existing is None:
            if upsert:
                self.documents.append(dict(update.get("$setOnInsert", {})))
                return SimpleNamespace(matched_count=0)
            return SimpleNamespace(matched_count=0)
        existing.update(update.get("$set", {}))
        return SimpleNamespace(matched_count=1)

    async def delete_many(self, query):
        before = len(self.documents)
        self.documents[:] = [item for item in self.documents if not _matches(item, query)]
        return type("DeleteResult", (), {"deleted_count": before - len(self.documents)})()


class Database:
    def __init__(self, announcements, reads=None):
        self.collections = {
            "announcements": Collection(announcements),
            "announcement_reads": Collection(reads),
        }

    def __getitem__(self, name):
        return self.collections[name]


def _api_client(database, identity):
    application = create_app(Settings(_env_file=None, mongodb_uri=None))

    async def provide_database():
        return database

    async def provide_identity():
        return identity

    application.dependency_overrides[get_database] = provide_database
    application.dependency_overrides[require_announcement_account] = provide_identity
    return TestClient(application)


def _authenticated_api_client(database, monkeypatch, *, account_type="student", deleted=False):
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin="http://localhost:5173",
    )
    application = create_app(settings)

    async def provide_database():
        return database

    async def provide_session(_database, token):
        if token != "valid-session":
            return None
        return (
            {"account_type": account_type, "csrf_token": "valid-csrf"},
            {"_id": f"{account_type}-id", "deleted": deleted},
        )

    application.dependency_overrides[get_database] = provide_database
    monkeypatch.setattr(announcement_routes, "get_session", provide_session)
    client = TestClient(application)
    client.cookies.set(settings.session_cookie_name, "valid-session")
    return client, settings


def _announcement(id: str, start: datetime, status="active"):
    return {
        "announcement_id": id,
        "content": f"Update {id}",
        "start_at": start,
        "end_at": start + timedelta(days=4),
        "status": status,
        "expires_at": start + timedelta(days=7),
    }


def _legacy_announcement(id: str, start: datetime, created: datetime):
    item = _announcement(id, start)
    item["created_at"] = created
    item.pop("published_at", None)
    item.pop("expires_at", None)
    return item


@pytest.mark.asyncio
async def test_recent_announcements_and_read_state_are_isolated_by_account_and_role():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    database = Database([
        _announcement("recent", now - timedelta(days=2)),
        _announcement("old", now - timedelta(days=8)),
        _announcement("future", now + timedelta(hours=1)),
        _announcement("deleted", now - timedelta(days=1), status="deleted"),
    ])

    first = await list_recent_announcements_for_account(
        database, account_type="student", account_id="student-1", now=now
    )
    assert [item["announcement_id"] for item in first] == ["recent"]
    assert first[0]["is_read"] is False
    assert await mark_announcement_read(
        database,
        announcement_id="recent",
        account_type="student",
        account_id="student-1",
        now=now,
    )

    student_one = await list_recent_announcements_for_account(
        database, account_type="student", account_id="student-1", unread_only=True, now=now
    )
    student_two = await list_recent_announcements_for_account(
        database, account_type="student", account_id="student-2", unread_only=True, now=now
    )
    admin_same_id = await list_recent_announcements_for_account(
        database, account_type="admin", account_id="student-1", unread_only=True, now=now
    )
    assert student_one == []
    assert [item["announcement_id"] for item in student_two] == ["recent"]
    assert [item["announcement_id"] for item in admin_same_id] == ["recent"]


@pytest.mark.asyncio
async def test_mark_all_as_read_covers_announcements_whose_events_are_ongoing():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    database = Database([
        _announcement("first", now - timedelta(days=1)),
        _announcement("second", now - timedelta(days=6)),
        _announcement("old", now - timedelta(days=9)),
    ])

    marked = await mark_all_recent_announcements_read(
        database, account_type="admin", account_id="admin-1", now=now
    )

    assert marked == 1
    remaining = await list_recent_announcements_for_account(
        database, account_type="admin", account_id="admin-1", unread_only=True, now=now
    )
    assert remaining == []
    assert len(database["announcement_reads"].documents) == 1


@pytest.mark.asyncio
async def test_read_status_cannot_be_added_for_expired_announcement():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    database = Database([_announcement("old", now - timedelta(days=8))])

    marked = await mark_announcement_read(
        database,
        announcement_id="old",
        account_type="student",
        account_id="student-1",
        now=now,
    )

    assert marked is False
    assert database["announcement_reads"].documents == []


@pytest.mark.asyncio
async def test_legacy_announcement_uses_created_at_instead_of_future_event_start():
    start = datetime(2026, 12, 17, tzinfo=timezone.utc)
    created = start - timedelta(days=20)
    database = Database([_legacy_announcement("scheduled-legacy", start, created)])

    before_start = await list_event_visible_announcements(
        database, now=start - timedelta(seconds=1)
    )
    recent_home_feed = await list_recent_announcements_for_account(
        database,
        account_type="student",
        account_id="student-1",
        now=start,
    )

    assert [item["announcement_id"] for item in before_start] == ["scheduled-legacy"]
    assert recent_home_feed == []
    assert await mark_announcement_read(
        database,
        announcement_id="scheduled-legacy",
        account_type="student",
        account_id="student-1",
        now=start,
    )
    assert database["announcement_reads"].documents[0]["expires_at"] == start + timedelta(days=4)


@pytest.mark.asyncio
async def test_legacy_announcement_expires_at_exact_seven_day_boundary():
    start = datetime(2026, 12, 17, tzinfo=timezone.utc)
    boundary = start + timedelta(days=7)
    database = Database([_legacy_announcement("scheduled-legacy", start, start - timedelta(days=20))])

    visible_at_boundary = await list_recent_announcements_for_account(
        database, account_type="student", account_id="student-1", now=boundary
    )
    markable_at_boundary = await mark_announcement_read(
        database,
        announcement_id="scheduled-legacy",
        account_type="student",
        account_id="student-1",
        now=boundary,
    )
    deleted = await cleanup_expired_announcements(database, now=boundary)

    assert visible_at_boundary == []
    assert markable_at_boundary is False
    assert deleted == 1
    assert database["announcements"].documents == []


@pytest.mark.asyncio
async def test_new_scheduled_announcement_visibility_and_exact_expiry_boundary():
    start = datetime(2026, 12, 17, tzinfo=timezone.utc)
    item = _announcement("scheduled-new", start)
    item["published_at"] = start
    item["expires_at"] = start + timedelta(days=7)
    database = Database([item])

    before_start = await list_recent_announcements(database, now=start - timedelta(seconds=1))
    at_start = await list_recent_announcements(database, now=start)
    at_expiry = await list_recent_announcements(database, now=start + timedelta(days=7))

    assert before_start == []
    assert [announcement["announcement_id"] for announcement in at_start] == ["scheduled-new"]
    assert at_expiry == []


@pytest.mark.asyncio
async def test_announcements_page_visibility_runs_from_publication_until_event_end():
    publication = datetime(2026, 12, 17, tzinfo=timezone.utc)
    current = publication + timedelta(days=12)
    ongoing = _announcement("ongoing", publication)
    ongoing.update(published_at=publication, end_at=publication + timedelta(days=13), expires_at=publication + timedelta(days=7))
    future = _announcement("future", current + timedelta(days=1))
    future.update(published_at=current + timedelta(days=1), end_at=current + timedelta(days=4))
    ended = _announcement("ended", publication)
    ended.update(published_at=publication, end_at=current)
    database = Database([ongoing, future, ended])

    visible = await list_event_visible_announcements(database, now=current)

    assert [item["announcement_id"] for item in visible] == ["ongoing"]


@pytest.mark.asyncio
async def test_cleanup_keeps_ongoing_announcement_even_if_legacy_expiry_passed():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    ongoing = _announcement("ongoing", now - timedelta(days=10))
    ongoing["expires_at"] = now - timedelta(days=3)
    ongoing["end_at"] = now + timedelta(days=1)
    database = Database([ongoing])

    deleted = await cleanup_expired_announcements(database, now=now)

    assert deleted == 0
    assert [item["announcement_id"] for item in database["announcements"].documents] == ["ongoing"]


@pytest.mark.asyncio
async def test_recent_announcements_are_sorted_by_publication_date_newest_first():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    older = _announcement("older", now - timedelta(days=2))
    older["published_at"] = now - timedelta(days=2)
    newest = _announcement("newest", now - timedelta(days=1))
    newest["published_at"] = now - timedelta(hours=1)
    newest["created_at"] = now - timedelta(days=3)
    database = Database([older, newest])

    items = await list_recent_announcements(database, now=now)
    page_items = await list_event_visible_announcements(database, now=now)

    assert [item["announcement_id"] for item in items] == ["newest", "older"]
    assert [item["announcement_id"] for item in page_items] == ["newest", "older"]


@pytest.mark.asyncio
async def test_december_20_to_22_publication_read_and_event_end_scenario():
    published = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    event_start = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)
    event_end = datetime(2026, 12, 22, 17, 0, tzinfo=timezone.utc)
    announcement_db = Database([])
    creator_id = ObjectId()
    announcement = await create_announcement(
        announcement_db,
        creator_id,
        "Campus tournament",
        event_start,
        event_end,
        "Tournament dates",
        now=published,
    )
    announcement_id = announcement["announcement_id"]
    announcement = await update_announcement(
        announcement_db,
        announcement_id,
        creator_id,
        "Updated tournament details",
        event_start,
        event_end,
        "Updated tournament dates",
        now=published + timedelta(seconds=30),
    )
    assert announcement is not None
    assert announcement["published_at"] == published
    assert announcement["content"] == "Updated tournament details"

    assert announcement["expires_at"] == published + timedelta(days=7)

    at_publication = published + timedelta(minutes=1)
    home_unread = await list_recent_announcements_for_account(
        announcement_db,
        account_type="student",
        account_id="student-1",
        unread_only=True,
        now=at_publication,
    )
    page_before_read = await list_event_visible_announcements_for_account(
        announcement_db,
        account_type="student",
        account_id="student-1",
        now=at_publication,
    )
    public_home = await list_public_event_visible_announcements(
        announcement_db, now=at_publication
    )
    assert [item["announcement_id"] for item in home_unread] == [announcement_id]
    assert [item["announcement_id"] for item in page_before_read] == [announcement_id]
    assert [item["announcement_id"] for item in public_home] == [announcement_id]

    assert await mark_announcement_read(
        announcement_db,
        announcement_id=announcement_id,
        account_type="student",
        account_id="student-1",
        now=at_publication,
    )
    home_after_read = await list_recent_announcements_for_account(
        announcement_db,
        account_type="student",
        account_id="student-1",
        unread_only=True,
        now=at_publication,
    )
    other_user_home = await list_recent_announcements_for_account(
        announcement_db,
        account_type="student",
        account_id="student-2",
        unread_only=True,
        now=at_publication,
    )
    page_after_read = await list_event_visible_announcements_for_account(
        announcement_db,
        account_type="student",
        account_id="student-1",
        now=at_publication,
    )
    assert home_after_read == []
    assert [item["announcement_id"] for item in other_user_home] == [announcement_id]
    assert page_after_read[0]["is_read"] is True

    for visible_at in (
        datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 22, 16, 59, tzinfo=timezone.utc),
    ):
        visible = await list_event_visible_announcements(
            announcement_db, now=visible_at
        )
        assert [item["announcement_id"] for item in visible] == [announcement_id]

    after_event = datetime(2026, 12, 22, 17, 1, tzinfo=timezone.utc)
    assert await list_event_visible_announcements(announcement_db, now=after_event) == []
    assert await cleanup_expired_announcements(
        announcement_db, now=published + timedelta(days=8)
    ) == 1


@pytest.mark.asyncio
async def test_home_seven_day_feeds_use_corrected_publication_for_legacy_records():
    now = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)
    event_start = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
    future_event = _announcement("legacy-future-event", event_start)
    future_event.update(
        created_at=now - timedelta(hours=1),
        published_at=event_start,
        end_at=datetime(2026, 12, 26, 17, 0, tzinfo=timezone.utc),
    )
    database = Database([future_event])

    public_home = await list_public_recent_announcements(database, now=now)
    unread_home = await list_recent_announcements_for_account(
        database,
        account_type="student",
        account_id="student-1",
        unread_only=True,
        now=now,
    )

    assert [item["announcement_id"] for item in public_home] == ["legacy-future-event"]
    assert [item["announcement_id"] for item in unread_home] == ["legacy-future-event"]


@pytest.mark.asyncio
async def test_announcement_exact_cutoff_is_not_listed_and_is_cleanup_eligible():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    item = _announcement("at-cutoff", now - timedelta(days=7))
    item["published_at"] = now - timedelta(days=7)
    item["expires_at"] = now
    database = Database([item])

    listed = await list_recent_announcements(database, now=now)
    deleted = await cleanup_expired_announcements(database, now=now)

    assert listed == []
    assert deleted == 1
    assert database["announcements"].documents == []


@pytest.mark.asyncio
async def test_cleanup_removes_old_announcements_and_expired_receipts_only():
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    database = Database(
        [
            _announcement("old", now - timedelta(days=8)),
            _announcement("recent", now - timedelta(days=6)),
        ],
        [
            {"announcement_id": "old", "expires_at": now - timedelta(seconds=1)},
            {"announcement_id": "recent", "expires_at": now + timedelta(days=1)},
        ],
    )

    deleted = await cleanup_expired_announcements(database, now=now)

    assert deleted == 1
    assert [item["announcement_id"] for item in database["announcements"].documents] == ["recent"]
    assert [item["announcement_id"] for item in database["announcement_reads"].documents] == ["recent"]


def test_announcement_api_lists_read_state_and_supports_mark_all():
    now = datetime.now(timezone.utc)
    database = Database([_announcement("one", now - timedelta(days=1))])
    identity = ({"_id": "student-id"}, "student", "student-id")

    with _api_client(database, identity) as client:
        listed = client.get("/api/announcements")
        assert listed.status_code == 200
        assert listed.json()[0]["is_read"] is False

        marked = client.post("/api/announcements/read-all")
        assert marked.status_code == 200
        assert marked.json() == {"marked_read": 1}

        unread = client.get("/api/announcements/unread")
        assert unread.status_code == 200
        assert unread.json() == []


def test_announcement_api_enforces_session_role_and_csrf(monkeypatch):
    now = datetime.now(timezone.utc)
    database = Database([_announcement("one", now - timedelta(days=1))])
    client, settings = _authenticated_api_client(database, monkeypatch, account_type="student")

    with client:
        client.cookies.clear()
        assert client.get("/api/announcements").status_code == 401
        client.cookies.set(settings.session_cookie_name, "valid-session")
        assert client.get("/api/announcements").status_code == 200
        assert client.post("/api/announcements/read-all").status_code == 403
        assert client.post(
            "/api/announcements/read-all",
            headers={"Origin": "https://invalid.example", "X-CSRF-Token": "valid-csrf"},
        ).status_code == 403
        marked = client.post(
            "/api/announcements/read-all",
            headers={"Origin": settings.frontend_origin, "X-CSRF-Token": "valid-csrf"},
        )
        assert marked.status_code == 200
        assert database["announcement_reads"].documents[0]["account_type"] == "student"

    admin_database = Database([_announcement("one", now - timedelta(days=1))])
    admin_client, admin_settings = _authenticated_api_client(
        admin_database, monkeypatch, account_type="admin"
    )
    with admin_client:
        admin_client.get("/api/announcements")
        admin_marked = admin_client.post(
            "/api/announcements/read-all",
            headers={"Origin": admin_settings.frontend_origin, "X-CSRF-Token": "valid-csrf"},
        )
        assert admin_marked.status_code == 200
        assert admin_database["announcement_reads"].documents[0]["account_type"] == "admin"

    deleted_admin, _ = _authenticated_api_client(
        admin_database, monkeypatch, account_type="admin", deleted=True
    )
    with deleted_admin:
        assert deleted_admin.get("/api/announcements").status_code == 403


def test_public_announcements_are_available_without_session_and_only_return_safe_recent_items():
    now = datetime.now(timezone.utc)
    recent = _announcement("recent", now - timedelta(days=2))
    recent["published_at"] = now - timedelta(days=2)
    recent["created_by_user_id"] = "private-admin-id"
    recent["internal_note"] = "private"
    ongoing = _announcement("ongoing", now - timedelta(days=12))
    ongoing.update(published_at=now - timedelta(days=12), end_at=now + timedelta(days=1))
    future_event = _announcement("future-event", now + timedelta(days=1))
    future_event.update(
        published_at=now,
        created_at=now,
        end_at=now + timedelta(days=4),
    )
    future = _announcement("future", now + timedelta(days=1))
    future["published_at"] = now + timedelta(days=1)
    draft = _announcement("draft", now - timedelta(days=1), status="draft")
    old = _announcement("old", now - timedelta(days=8))
    deleted = _announcement("deleted", now - timedelta(days=1), status="deleted")
    database = Database([recent, ongoing, future_event, future, draft, old, deleted])
    settings = Settings(_env_file=None, mongodb_uri=None)
    application = create_app(settings)

    async def provide_database():
        return database

    application.dependency_overrides[get_database] = provide_database
    with TestClient(application) as client:
        response = client.get("/api/announcements/active")
        assert response.status_code == 200
        payload = response.json()
        assert [item["announcement_id"] for item in payload] == ["future-event", "recent"]
        assert set(payload[0]) == {
            "announcement_id", "title", "content", "start_at", "end_at", "published_at"
        }
        assert "private-admin-id" not in response.text
        assert "internal_note" not in response.text
        assert "is_read" not in response.text

        page_feed = client.get("/api/announcements/public")
        assert page_feed.status_code == 200
        assert [item["announcement_id"] for item in page_feed.json()] == [
            "future-event", "recent", "ongoing"
        ]

        assert client.post("/api/announcements/recent/read").status_code == 401
        assert client.post("/api/announcements/read-all").status_code == 401
        assert client.get("/api/announcements").status_code == 401

        assert client.get("/api/admin/announcements").status_code == 401
        assert client.get("/api/admin/announcements/active").status_code == 401
        assert client.post("/api/admin/announcements", json={
            "content": "New update",
            "start_at": now.isoformat(),
            "end_at": (now + timedelta(days=1)).isoformat(),
        }).status_code == 401
        assert client.put("/api/admin/announcements/recent", json={
            "content": "Edited update",
            "start_at": now.isoformat(),
            "end_at": (now + timedelta(days=1)).isoformat(),
        }).status_code == 401
        assert client.delete("/api/admin/announcements/recent").status_code == 401


def test_stale_future_start_publication_is_visible_to_guests_students_and_admins(monkeypatch):
    now = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(announcement_persistence, "datetime", FrozenDateTime)
    created = now - timedelta(hours=1)
    event_start = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
    event_end = datetime(2026, 12, 26, 17, 0, tzinfo=timezone.utc)
    future_event = _announcement("future-event", event_start)
    future_event.update(
        _id=ObjectId(),
        created_by_user_id=ObjectId(),
        created_at=created,
        published_at=event_start,
        end_at=event_end,
    )
    expired = _announcement("expired", datetime(2026, 12, 17, tzinfo=timezone.utc))
    expired.update(
        _id=ObjectId(),
        created_by_user_id=ObjectId(),
        created_at=datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc),
        published_at=datetime(2026, 12, 17, 9, 0, tzinfo=timezone.utc),
        end_at=datetime(2026, 12, 18, tzinfo=timezone.utc),
    )
    database = Database(
        [future_event, expired],
        [{
            "announcement_id": "future-event",
            "account_type": "student",
            "account_id": "student-id",
            "read_at": now,
        }],
    )

    application = create_app(Settings(_env_file=None, mongodb_uri=None))

    async def provide_database():
        return database

    async def provide_admin():
        return ({"csrf_token": "admin-csrf"}, {"_id": ObjectId()})

    application.dependency_overrides[get_database] = provide_database
    application.dependency_overrides[require_admin] = provide_admin
    with TestClient(application) as client:
        admin_records = client.get("/api/admin/announcements")
        public_feed = client.get("/api/announcements/public")
        assert admin_records.status_code == 200
        assert [item["announcement_id"] for item in admin_records.json()] == [
            "expired", "future-event"
        ]
        assert public_feed.status_code == 200
        public_items = public_feed.json()
        assert [item["announcement_id"] for item in public_items] == ["future-event"]
        assert public_items[0]["published_at"] == created.isoformat()
        assert "is_read" not in public_items[0]

    student_client, _ = _authenticated_api_client(
        database, monkeypatch, account_type="student"
    )
    with student_client:
        student_items = student_client.get("/api/announcements").json()
        assert [item["announcement_id"] for item in student_items] == ["future-event"]
        assert student_items[0]["is_read"] is True
        assert student_items[0]["published_at"] == created.isoformat()

    admin_client, _ = _authenticated_api_client(
        database, monkeypatch, account_type="admin"
    )
    with admin_client:
        admin_items = admin_client.get("/api/announcements").json()
        assert [item["announcement_id"] for item in admin_items] == ["future-event"]
        assert admin_items[0]["is_read"] is False
        assert admin_items[0]["published_at"] == created.isoformat()


@pytest.mark.asyncio
async def test_cleanup_loop_survives_unexpected_error_and_can_be_cancelled(monkeypatch, caplog):
    import asyncio

    calls = 0
    cleanup_succeeded = asyncio.Event()
    original_sleep = asyncio.sleep

    async def fail_once_then_succeed(_database):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("sensitive internal message")
        cleanup_succeeded.set()
        return 0

    async def cooperative_sleep(_seconds):
        await original_sleep(0)

    monkeypatch.setattr("app.main.cleanup_expired_announcements", fail_once_then_succeed)
    monkeypatch.setattr("app.main.asyncio.sleep", cooperative_sleep)

    task = asyncio.create_task(_announcement_cleanup_loop(object()))
    try:
        await asyncio.wait_for(cleanup_succeeded.wait(), timeout=1)
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    assert calls >= 2
    assert "category=unexpected_cleanup_error" in caplog.text
    assert "sensitive internal message" not in caplog.text
