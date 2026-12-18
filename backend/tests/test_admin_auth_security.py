from datetime import datetime, timezone
from typing import Any

import pytest
from argon2 import PasswordHasher
from bson import ObjectId
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.e3_persistence.admin_accounts import register_admin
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
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def with_transaction(self, callback):
        return await callback(self)


class TransactionClient:
    def start_session(self):
        return TransactionSession()


class AccountCollection:
    def __init__(self) -> None:
        self.documents: list[dict[str, Any]] = []

    async def find_one(self, query, **_kwargs):
        if "$expr" in query:
            return None
        for document in self.documents:
            if all(document.get(key) == value for key, value in query.items()):
                return document
        return None

    async def insert_one(self, document, **_kwargs):
        self.documents.append(document.copy())


class AccountDatabase:
    def __init__(self) -> None:
        self.client = TransactionClient()
        self.collections = {
            "admins": AccountCollection(),
            "users": AccountCollection(),
            "account_emails": AccountCollection(),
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

    monkeypatch.setattr(admin_routes, "register_admin", should_not_register)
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

    async def register_mock(_database, full_name, email, mobile_number, _password):
        assert email == "admin@example.com"
        return {
            "_id": admin_id,
            "full_name": full_name,
            "email": email,
            "mobile_number": mobile_number,
            "password_hash": "$argon2id$never-return-this",
        }

    async def create_session_mock(*_args, **_kwargs):
        return "session-token-secret", "csrf-visible", now

    monkeypatch.setattr(admin_routes, "register_admin", register_mock)
    monkeypatch.setattr(admin_routes, "create_session", create_session_mock)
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

    assert response.status_code == 201
    assert response.json() == {
        "user": {
            "id": str(admin_id),
            "full_name": "Admin User",
            "email": "admin@example.com",
            "mobile_number": "9876543210",
            "account_type": "admin",
        },
        "csrf_token": "csrf-visible",
    }
    assert "password_hash" not in response.text
    assert "session-token-secret" not in response.text
    assert "local-test-secret" not in response.text
    assert any(
        key.startswith("admin-register-email:admin@example.com:")
        for key in database.rates.keys
    )
    assert response.cookies.get(settings.session_cookie_name) == "session-token-secret"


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
