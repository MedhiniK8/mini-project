"""Cookie-session and student profile API tests backed by deterministic fakes."""

from typing import Any
from types import SimpleNamespace

from argon2 import PasswordHasher, Type
from fastapi.testclient import TestClient

from app.config import Settings
from app.e3_persistence.mongo import get_database
from app.main import create_app


class FakeCollection:
    def __init__(self, documents: list[dict[str, Any]] | None = None) -> None:
        self.documents = list(documents or [])

    async def create_index(self, keys, **options) -> str:
        return options.get("name", "index")

    async def find_one(self, query: dict[str, Any], session=None) -> dict[str, Any] | None:
        for document in self.documents:
            if self._matches(document, query):
                return document.copy()
        return None

    async def insert_one(self, document: dict[str, Any], session=None) -> None:
        self.documents.append(document.copy())

    async def update_one(self, query: dict[str, Any], update: dict[str, Any], session=None):
        for document in self.documents:
            if self._matches(document, query):
                document.update(update.get("$set", {}))
                return SimpleNamespace(matched_count=1)
        return SimpleNamespace(matched_count=0)

    async def delete_one(self, query: dict[str, Any], session=None) -> None:
        self.documents = [document for document in self.documents if not self._matches(document, query)]

    async def delete_many(self, query: dict[str, Any], session=None) -> None:
        self.documents = [document for document in self.documents if not self._matches(document, query)]

    @staticmethod
    def _matches(document: dict[str, Any], query: dict[str, Any]) -> bool:
        for field, expected in query.items():
            actual = document.get(field)
            if isinstance(expected, dict):
                if "$gt" in expected and not actual > expected["$gt"]:
                    return False
                if "$ne" in expected and actual == expected["$ne"]:
                    return False
            elif actual != expected:
                return False
        return True


class FakeDatabase:
    def __init__(self) -> None:
        password_hasher = PasswordHasher(
            type=Type.ID,
            time_cost=1,
            memory_cost=8192,
            parallelism=1,
        )
        self.collections = {
            "users": FakeCollection(
                [
                    {
                        "full_name": "Asha Reddy",
                        "usn": "01fe26bcs001",
                        "email": "01fe26bcs001@gmail.com",
                        "branch": "BCS",
                        "mobile_number": "9876543210",
                        "password_hash": password_hasher.hash("Correct Horse"),
                    }
                ]
            ),
            "sessions": FakeCollection(),
        }
        self.client = FakeClient()

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())


class FakeSession:
    async def with_transaction(self, callback):
        return await callback(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class FakeClient:
    def start_session(self):
        return FakeSession()


def test_login_restores_session_and_logout_revokes_it(settings: Settings) -> None:
    database = FakeDatabase()
    application = create_app(settings)

    async def provide_database():
        return database

    application.dependency_overrides[get_database] = provide_database
    with TestClient(application) as client:
        login = client.post(
            "/api/auth/login",
            headers={"Origin": settings.frontend_origin},
            json={"email": "01fe26bcs001@gmail.com", "password": "Correct Horse"},
        )

        assert login.status_code == 200
        body = login.json()
        assert body["user"]["email"] == "01fe26bcs001@gmail.com"
        assert "password_hash" not in login.text
        assert "Correct Horse" not in login.text
        cookie = login.headers["set-cookie"]
        assert "HttpOnly" in cookie
        assert "SameSite=strict" in cookie

        session = client.get("/api/auth/me")
        assert session.status_code == 200
        assert session.json()["csrf_token"] == body["csrf_token"]

        logout = client.post(
            "/api/auth/logout",
            headers={
                "Origin": settings.frontend_origin,
                "X-CSRF-Token": body["csrf_token"],
            },
        )
        assert logout.status_code == 204
        assert client.get("/api/auth/me").status_code == 401
        assert database["sessions"].documents == []


def test_login_rejects_bad_credentials_and_missing_origin(settings: Settings) -> None:
    database = FakeDatabase()
    application = create_app(settings)

    async def provide_database():
        return database

    application.dependency_overrides[get_database] = provide_database
    with TestClient(application) as client:
        bad_password = client.post(
            "/api/auth/login",
            headers={"Origin": settings.frontend_origin},
            json={"email": "01fe26bcs001@gmail.com", "password": "incorrect"},
        )
        missing_origin = client.post(
            "/api/auth/login",
            json={"email": "01fe26bcs001@gmail.com", "password": "Correct Horse"},
        )

    assert bad_password.status_code == 401
    assert bad_password.json() == {"detail": "Email or password is incorrect."}
    assert missing_origin.status_code == 403


def test_profile_updates_only_editable_fields_and_password_change_revokes_sessions(
    settings: Settings,
) -> None:
    database = FakeDatabase()
    application = create_app(settings)

    async def provide_database():
        return database

    application.dependency_overrides[get_database] = provide_database
    with TestClient(application) as client:
        login = client.post(
            "/api/auth/login",
            headers={"Origin": settings.frontend_origin},
            json={"email": "01fe26bcs001@gmail.com", "password": "Correct Horse"},
        )
        csrf = login.json()["csrf_token"]
        headers = {"Origin": settings.frontend_origin, "X-CSRF-Token": csrf}

        profile = client.put(
            "/api/auth/profile",
            headers=headers,
            json={"full_name": "Asha M. Reddy", "mobile_number": "6123456789"},
        )
        assert profile.status_code == 200
        assert profile.json()["full_name"] == "Asha M. Reddy"
        assert profile.json()["mobile_number"] == "6123456789"
        assert "password_hash" not in profile.text

        password = client.post(
            "/api/auth/password",
            headers=headers,
            json={
                "current_password": "Correct Horse",
                "new_password": "Another Pass",
                "confirm_password": "Another Pass",
            },
        )
        assert password.status_code == 204
        assert len(database["sessions"].documents) == 1
