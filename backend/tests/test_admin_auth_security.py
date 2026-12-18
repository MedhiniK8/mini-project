from datetime import datetime, timezone
from copy import deepcopy
from typing import Any

import pytest
from argon2 import PasswordHasher
from bson import ObjectId
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pymongo.errors import OperationFailure, PyMongoError

from app.config import Settings
from app.e3_persistence.admin_accounts import register_admin, register_admin_with_session
from app.e3_persistence.mongo import get_database
from app.e4_communication import admin_routes
from app.main import create_app


class RateCollection:
    def __init__(self) -> None:
        self.keys: list[str] = []

    async def find_one_and_update(self, query, *_args, **_kwargs):
        self.keys.append(query["_id"])
        return {"count": 1}


class RateDatabase:
    def __init__(self) -> None:
        self.rates = RateCollection()

    def __getitem__(self, name):
        if name == "rate_limits":
            return self.rates
        raise AssertionError(f"Unexpected collection access: {name}")


class TransactionSession:
    def __init__(self, database=None):
        self.database = database
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def with_transaction(self, callback):
        snapshots = {
            name: deepcopy(collection.documents)
            for name, collection in self.database.collections.items()
        } if self.database is not None else None
        try:
            return await callback(self)
        except Exception:
            if snapshots is not None:
                for name, documents in snapshots.items():
                    self.database.collections[name].documents = documents
            raise


class TransactionClient:
    def __init__(self, database=None):
        self.database = database

    def start_session(self):
        return TransactionSession(self.database)


class AccountCollection:
    def __init__(self) -> None:
        self.documents: list[dict[str, Any]] = []
        self.fail_inserts = False

    async def find_one(self, query, **_kwargs):
        if "$expr" in query:
            for document in self.documents:
                if document.get("email", "").strip().lower() == query["$expr"]["$eq"][1]:
                    return document
            return None
        for document in self.documents:
            matches = True
            for key, value in query.items():
                if isinstance(value, dict) and "$gt" in value:
                    matches = document.get(key) > value["$gt"]
                else:
                    matches = document.get(key) == value
                if not matches:
                    break
            if matches:
                return document
        return None

    async def insert_one(self, document, **_kwargs):
        if self.fail_inserts:
            raise OperationFailure("simulated database write failure")
        self.documents.append(document.copy())


class AccountDatabase:
    def __init__(self) -> None:
        self.client = TransactionClient(self)
        self.collections = {
            "admins": AccountCollection(),
            "users": AccountCollection(),
            "account_emails": AccountCollection(),
            "sessions": AccountCollection(),
        }

    def __getitem__(self, name):
        return self.collections[name]


def _client(settings: Settings, database):
    application = create_app(settings)

    async def provide_database():
        return database

    application.dependency_overrides[get_database] = provide_database
    return TestClient(application)


def _registration_body(secret: str) -> dict[str, str]:
    return {
        "full_name": "Admin User",
        "email": "  Admin@Example.com ",
        "mobile_number": "9876543210",
        "password": "SecureAdmin123",
        "confirm_password": "SecureAdmin123",
        "registration_secret": secret,
    }


def test_admin_registration_rejects_missing_or_invalid_secret_safely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def should_not_register(*_args, **_kwargs):
        raise AssertionError("Invalid registration secret reached persistence.")

    monkeypatch.setattr(admin_routes, "start_registration_challenge", should_not_register)
    database = RateDatabase()
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        admin_registration_secret=SecretStr("local-test-secret"),
        frontend_origin="http://localhost:5173",
    )
    with _client(settings, database) as client:
        missing = client.post(
            "/api/admin/register",
            json={key: value for key, value in _registration_body("x").items() if key != "registration_secret"},
            headers={"Origin": settings.frontend_origin},
        )
        invalid = client.post(
            "/api/admin/register",
            json=_registration_body("wrong-secret"),
            headers={"Origin": settings.frontend_origin},
        )
        wrong_origin = client.post(
            "/api/admin/register",
            json=_registration_body("wrong-secret"),
            headers={"Origin": "https://example.invalid"},
        )

    assert missing.status_code == 422
    assert invalid.status_code == 403
    assert wrong_origin.status_code == 403
    assert "wrong-secret" not in invalid.text
    assert "local-test-secret" not in invalid.text
    assert len(database.rates.keys) == 2
    assert any(
        key.startswith("admin-register-email:admin@example.com:")
        for key in database.rates.keys
    )


def test_admin_registration_email_rate_key_is_normalized_and_response_is_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = RateDatabase()
    admin_id = ObjectId()
    now = datetime.now(timezone.utc)

    async def register_mock(_database, _settings, *, purpose, email, pending_registration):
        assert purpose == "admin_registration"
        assert email == "admin@example.com"
        assert pending_registration["password_hash"].startswith("$argon2id$")
        assert "registration_secret" not in pending_registration
        return str(admin_id)

    monkeypatch.setattr(admin_routes, "start_registration_challenge", register_mock)
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        admin_registration_secret=SecretStr("local-test-secret"),
        frontend_origin="http://localhost:5173",
    )

    with _client(settings, database) as client:
        response = client.post(
            "/api/admin/register",
            json=_registration_body("local-test-secret"),
            headers={"Origin": settings.frontend_origin},
        )

    assert response.status_code == 202
    assert response.json() == {
        "status": "verification_required",
        "challenge_id": str(admin_id),
        "expires_in_seconds": 300,
        "resend_after_seconds": 60,
    }
    assert "password_hash" not in response.text
    assert "local-test-secret" not in response.text
    assert any(
        key.startswith("admin-register-email:admin@example.com:")
        for key in database.rates.keys
    )
    assert response.cookies.get(settings.session_cookie_name) is None


@pytest.mark.parametrize(
    "email",
    [
        "admin@a..b",
        "@example.com",
        "admin@",
        "admin@@example.com",
        ".admin@example.com",
        "admin.@example.com",
        "admin user@example.com",
        "admin@-example.com",
        "admin@example-.com",
        "admin@example..com",
        "admin@example.c@m",
    ],
)
def test_admin_registration_rejects_malformed_email_before_challenge_creation(
    monkeypatch: pytest.MonkeyPatch, email: str
) -> None:
    async def should_not_create_challenge(*_args, **_kwargs):
        raise AssertionError("Malformed email reached OTP challenge creation.")

    monkeypatch.setattr(admin_routes, "start_registration_challenge", should_not_create_challenge)
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        admin_registration_secret=SecretStr("local-test-secret"),
        frontend_origin="http://localhost:5173",
    )
    with _client(settings, RateDatabase()) as client:
        response = client.post(
            "/api/admin/register",
            json={**_registration_body("local-test-secret"), "email": email},
            headers={"Origin": settings.frontend_origin},
        )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "email"


def test_admin_registration_accepts_normalized_non_student_domain_email(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed = {}

    async def create_challenge(_database, _settings, *, email, pending_registration, **_kwargs):
        observed["email"] = email
        observed["pending_email"] = pending_registration["email"]
        return str(ObjectId())

    monkeypatch.setattr(admin_routes, "start_registration_challenge", create_challenge)
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        admin_registration_secret=SecretStr("local-test-secret"),
        frontend_origin="http://localhost:5173",
    )
    with _client(settings, RateDatabase()) as client:
        response = client.post(
            "/api/admin/register",
            json={**_registration_body("local-test-secret"), "email": "  Admin@Example.org  "},
            headers={"Origin": settings.frontend_origin},
        )

    assert response.status_code == 202
    assert observed == {"email": "admin@example.org", "pending_email": "admin@example.org"}


def test_admin_registration_reports_validation_and_storage_failures_safely(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        admin_registration_secret=SecretStr("local-test-secret"),
        frontend_origin="http://localhost:5173",
    )
    database = RateDatabase()

    async def storage_failure(*_args, **_kwargs):
        raise OperationFailure("internal database detail")

    monkeypatch.setattr(admin_routes, "start_registration_challenge", storage_failure)
    with _client(settings, database) as client:
        invalid = client.post(
            "/api/admin/register",
            json={**_registration_body("local-test-secret"), "mobile_number": "123"},
            headers={"Origin": settings.frontend_origin},
        )
        failed = client.post(
            "/api/admin/register",
            json=_registration_body("local-test-secret"),
            headers={"Origin": settings.frontend_origin},
        )

    assert invalid.status_code == 422
    assert failed.status_code == 503
    assert failed.json() == {
        "detail": "Administrator registration is temporarily unavailable."
    }
    assert "internal database detail" not in failed.text


def test_admin_registration_returns_conflict_for_duplicate_email(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.e3_persistence.admin_accounts import AdminEmailConflict

    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        admin_registration_secret=SecretStr("local-test-secret"),
        frontend_origin="http://localhost:5173",
    )

    calls = 0

    async def duplicate_or_new(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise AdminEmailConflict
        return str(ObjectId())

    monkeypatch.setattr(admin_routes, "start_registration_challenge", duplicate_or_new)
    with _client(settings, RateDatabase()) as client:
        responses = [
            client.post(
                "/api/admin/register",
                json=_registration_body("local-test-secret"),
                headers={"Origin": settings.frontend_origin},
            )
            for _ in range(2)
        ]

    duplicate, new = responses
    assert duplicate.status_code == new.status_code == 202
    assert duplicate.json() | {"challenge_id": new.json()["challenge_id"]} == new.json()


@pytest.mark.asyncio
async def test_admin_account_persists_argon2id_hash_and_normalized_email() -> None:
    database = AccountDatabase()
    admin = await register_admin(
        database,
        "Admin User",
        "  Admin@Example.com ",
        "9876543210",
        "SecureAdmin123",
    )

    stored = database["admins"].documents[0]
    assert admin["_id"] == stored["_id"]
    assert stored["email"] == "admin@example.com"
    assert stored["password_hash"].startswith("$argon2id$")
    assert PasswordHasher().verify(stored["password_hash"], "SecureAdmin123")
    assert database["account_emails"].documents[0]["account_id"] == stored["_id"]


@pytest.mark.asyncio
async def test_admin_registration_persists_a_usable_session_with_the_account() -> None:
    from app.e3_persistence.authentication import get_session

    database = AccountDatabase()
    admin, token, csrf, _ = await register_admin_with_session(
        database,
        "Admin User",
        "admin@example.com",
        "9876543210",
        "SecureAdmin123",
        3600,
    )

    authenticated = await get_session(database, token)
    assert authenticated is not None
    session, account = authenticated
    assert account["_id"] == admin["_id"]
    assert session["csrf_token"] == csrf
    assert session["account_type"] == "admin"
    assert database["sessions"].documents[0]["token_hash"] != token


@pytest.mark.asyncio
async def test_admin_registration_rolls_back_account_when_session_write_fails() -> None:
    database = AccountDatabase()
    database["sessions"].fail_inserts = True

    with pytest.raises(PyMongoError):
        await register_admin_with_session(
            database,
            "Admin User",
            "admin@example.com",
            "9876543210",
            "SecureAdmin123",
            3600,
        )

    assert database["admins"].documents == []
    assert database["account_emails"].documents == []


@pytest.mark.asyncio
async def test_admin_registration_rejects_existing_admin_or_student_email() -> None:
    from app.e3_persistence.admin_accounts import AdminEmailConflict

    for collection_name in ("admins", "users"):
        database = AccountDatabase()
        database[collection_name].documents.append({"email": "admin@example.com"})
        with pytest.raises(AdminEmailConflict):
            await register_admin_with_session(
                database,
                "Admin User",
                " Admin@Example.com ",
                "9876543210",
                "SecureAdmin123",
                3600,
            )


def test_student_session_cannot_access_admin_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = object()
    settings = Settings(
        _env_file=None,
        mongodb_uri=None,
        frontend_origin="http://localhost:5173",
    )
    application = create_app(settings)

    async def provide_database():
        return database

    async def student_session(_database, _token):
        return (
            {"account_type": "student", "csrf_token": "student-csrf"},
            {"usn": "student-01", "full_name": "Student"},
        )

    monkeypatch.setattr(admin_routes, "get_session", student_session)
    application.dependency_overrides[get_database] = provide_database
    with TestClient(application) as client:
        client.cookies.set(settings.session_cookie_name, "student-session")
        response = client.get("/api/admin/me")

    assert response.status_code == 403
