"""Common Student/Admin login tests using in-memory MongoDB fakes."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
from typing import Any

import pytest
from argon2 import PasswordHasher, Type
from bson import ObjectId
from fastapi.testclient import TestClient

from app.config import Settings
from app.e3_persistence.authentication import get_session
from app.e3_persistence.mongo import get_database
from app.main import create_app


class FakeCollection:
    def __init__(self, documents: list[dict[str, Any]] | None = None) -> None:
        self.documents = list(documents or [])

    async def find_one(self, query: dict[str, Any], session=None) -> dict[str, Any] | None:
        for document in self.documents:
            if self._matches(document, query):
                return deepcopy(document)
        return None

    async def insert_one(self, document: dict[str, Any], session=None) -> None:
        self.documents.append(deepcopy(document))

    async def delete_one(self, query: dict[str, Any], session=None) -> None:
        for index, document in enumerate(self.documents):
            if self._matches(document, query):
                del self.documents[index]
                return

    async def find_one_and_update(self, query, update, **_kwargs):
        key = query["_id"]
        document = next((item for item in self.documents if item.get("_id") == key), None)
        if document is None:
            document = {"_id": key}
            document.update(update.get("$setOnInsert", {}))
            self.documents.append(document)
        document["count"] = document.get("count", 0) + update["$inc"]["count"]
        return deepcopy(document)

    @staticmethod
    def _matches(document: dict[str, Any], query: dict[str, Any]) -> bool:
        if "$expr" in query:
            target_email = query["$expr"]["$eq"][1]
            email = document.get("email")
            return isinstance(email, str) and email.strip().lower() == target_email
        for field, expected in query.items():
            actual = document.get(field)
            if isinstance(expected, dict):
                if "$gt" in expected and (actual is None or actual <= expected["$gt"]):
                    return False
                if "$ne" in expected and actual == expected["$ne"]:
                    return False
            elif actual != expected:
                return False
        return True


class FakeMongoSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def with_transaction(self, callback):
        return await callback(self)


class FakeMongoClient:
    def start_session(self):
        return FakeMongoSession()


class FakeDatabase:
    def __init__(self, duplicate_email: bool = False) -> None:
        password_hasher = PasswordHasher(
            type=Type.ID,
            time_cost=1,
            memory_cost=8192,
            parallelism=1,
        )
        student_email = "same@example.com" if duplicate_email else "student@example.com"
        self.collections = {
            "users": FakeCollection([{
                "_id": ObjectId(),
                "full_name": "Student Example",
                "usn": "01fe26bcs001",
                "email": student_email,
                "branch": "BCS",
                "mobile_number": "9876543210",
                "password_hash": password_hasher.hash("StudentPass123"),
            }]),
            "admins": FakeCollection([
                {
                    "_id": ObjectId(),
                    "full_name": "First Admin",
                    "email": " First.Admin@Example.com ",
                    "mobile_number": "9876543211",
                    "password_hash": password_hasher.hash("FirstAdmin123"),
                },
                {
                    "_id": ObjectId(),
                    "full_name": "Second Admin",
                    "email": (
                        "SAME@example.com" if duplicate_email else "second.admin@example.com"
                    ),
                    "mobile_number": "9876543212",
                    "password_hash": password_hasher.hash(
                        "StudentPass123" if duplicate_email else "SecondAdmin123"
                    ),
                },
            ]),
            "sessions": FakeCollection(),
            "rate_limits": FakeCollection(),
        }
        self.client = FakeMongoClient()

    def __getitem__(self, collection_name: str) -> FakeCollection:
        return self.collections[collection_name]


def create_test_client(settings: Settings, database: FakeDatabase) -> TestClient:
    application = create_app(settings)

    async def provide_database() -> FakeDatabase:
        return database

    application.dependency_overrides[get_database] = provide_database
    return TestClient(application)


@pytest.mark.parametrize(
    ("email", "password", "account_type", "name", "identity_path", "other_path", "logout_path"),
    [
        (
            "student@example.com",
            "StudentPass123",
            "student",
            "Student Example",
            "/api/auth/me",
            "/api/admin/me",
            "/api/auth/logout",
        ),
        (
            "first.admin@example.com",
            "FirstAdmin123",
            "admin",
            "First Admin",
            "/api/admin/me",
            "/api/auth/me",
            "/api/admin/logout",
        ),
        (
            "SECOND.ADMIN@example.com",
            "SecondAdmin123",
            "admin",
            "Second Admin",
            "/api/admin/me",
            "/api/auth/me",
            "/api/admin/logout",
        ),
    ],
)
def test_common_login_authenticates_students_and_both_existing_admins(
    settings: Settings,
    email: str,
    password: str,
    account_type: str,
    name: str,
    identity_path: str,
    other_path: str,
    logout_path: str,
) -> None:
    database = FakeDatabase()
    with create_test_client(settings, database) as client:
        response = client.post(
            "/api/auth/common-login",
            headers={"Origin": settings.frontend_origin},
            json={"email": email, "password": password},
        )

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["account_type"] == account_type
        assert body["user"]["full_name"] == name
        assert "password_hash" not in response.text
        assert password not in response.text
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie
        assert "SameSite=strict" in cookie
        assert len(database["sessions"].documents) == 1
        assert database["sessions"].documents[0]["account_type"] == account_type

        restored = client.get(identity_path)
        assert restored.status_code == 200
        assert restored.json()["user"]["full_name"] == name
        assert client.get(other_path).status_code == 403

        logout_headers = {
            "Origin": settings.frontend_origin,
            "X-CSRF-Token": body["csrf_token"],
        }
        assert client.post(logout_path, headers=logout_headers).status_code == 204
        assert client.get(identity_path).status_code == 401
        assert database["sessions"].documents == []


@pytest.mark.parametrize(
    ("email", "password", "identity_path", "logout_path"),
    [
        ("student@example.com", "StudentPass123", "/api/auth/me", "/api/auth/logout"),
        ("first.admin@example.com", "FirstAdmin123", "/api/admin/me", "/api/admin/logout"),
    ],
)
@pytest.mark.parametrize(
    "frontend_origin",
    [
        "https://mini-project-tan-nine.vercel.app",
        "https://mini-project-hfwhtpnt1-medhinik8s-projects.vercel.app",
    ],
)
def test_cross_site_cookie_login_restore_logout_and_cors(
    email: str,
    password: str,
    identity_path: str,
    logout_path: str,
    frontend_origin: str,
) -> None:
    settings = Settings(
        _env_file=None,
        frontend_origin=frontend_origin,
    )
    application = create_app(settings)
    database = FakeDatabase()

    async def provide_database() -> FakeDatabase:
        return database

    application.dependency_overrides[get_database] = provide_database
    with TestClient(application, base_url="https://testserver") as client:
        preflight = client.options(
            "/api/auth/common-login",
            headers={
                "Origin": frontend_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == frontend_origin
        assert preflight.headers["access-control-allow-credentials"] == "true"

        login = client.post(
            "/api/auth/common-login",
            headers={"Origin": frontend_origin},
            json={"email": email, "password": password},
        )
        assert login.status_code == 200
        set_cookie = login.headers["set-cookie"].lower()
        assert "samesite=none" in set_cookie
        assert "secure" in set_cookie
        assert "httponly" in set_cookie

        restored = client.get(identity_path)
        assert restored.status_code == 200

        logout = client.post(
            logout_path,
            headers={
                "Origin": frontend_origin,
                "X-CSRF-Token": login.json()["csrf_token"],
            },
        )
        assert logout.status_code == 204
        deleted_cookie = logout.headers["set-cookie"].lower()
        assert "samesite=none" in deleted_cookie
        assert "secure" in deleted_cookie
        assert client.get(identity_path).status_code == 401
        assert database["sessions"].documents == []


@pytest.mark.parametrize(
    "frontend_origin",
    [
        "https://mini-project-tan-nine.vercel.app",
        "https://mini-project-hfwhtpnt1-medhinik8s-projects.vercel.app",
    ],
)
def test_vercel_origins_receive_exact_cors_allowlist_with_credentials(
    frontend_origin: str,
) -> None:
    settings = Settings(_env_file=None, frontend_origin=frontend_origin)
    application = create_app(settings)

    with TestClient(application) as client:
        response = client.options(
            "/api/auth/common-login",
            headers={
                "Origin": frontend_origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == frontend_origin
    assert response.headers["access-control-allow-credentials"] == "true"


def test_common_login_rejects_invalid_credentials_without_creating_a_session(
    settings: Settings,
) -> None:
    database = FakeDatabase()
    with create_test_client(settings, database) as client:
        response = client.post(
            "/api/auth/common-login",
            headers={"Origin": settings.frontend_origin},
            json={"email": "student@example.com", "password": "wrong"},
        )
        unknown_email = client.post(
            "/api/auth/common-login",
            headers={"Origin": settings.frontend_origin},
            json={"email": "unknown@example.com", "password": "wrong"},
        )

    assert response.status_code == unknown_email.status_code == 401
    assert response.json() == unknown_email.json() == {
        "detail": "Email or password is incorrect."
    }
    assert database["sessions"].documents == []


def test_common_login_rejects_duplicate_email_across_roles_as_ambiguous(
    settings: Settings,
) -> None:
    database = FakeDatabase(duplicate_email=True)
    with create_test_client(settings, database) as client:
        response = client.post(
            "/api/auth/common-login",
            headers={"Origin": settings.frontend_origin},
            json={"email": "same@example.com", "password": "StudentPass123"},
        )

    assert response.status_code == 401
    assert response.json() == {"detail": "Email or password is incorrect."}
    assert database["sessions"].documents == []


def test_common_login_rejects_frontend_role_selection_and_missing_origin(
    settings: Settings,
) -> None:
    database = FakeDatabase()
    with create_test_client(settings, database) as client:
        role_selection = client.post(
            "/api/auth/common-login",
            headers={"Origin": settings.frontend_origin},
            json={
                "email": "student@example.com",
                "password": "StudentPass123",
                "role": "admin",
            },
        )
        missing_origin = client.post(
            "/api/auth/common-login",
            json={"email": "student@example.com", "password": "StudentPass123"},
        )

    assert role_selection.status_code == 422
    assert missing_origin.status_code == 403
    assert database["sessions"].documents == []


def test_common_login_rate_limits_repeated_email_attempts(settings: Settings) -> None:
    database = FakeDatabase()
    with create_test_client(settings, database) as client:
        responses = [
            client.post(
                "/api/auth/common-login",
                headers={"Origin": settings.frontend_origin},
                json={"email": "unknown@example.com", "password": "wrong"},
            )
            for _ in range(11)
        ]

    assert [response.status_code for response in responses[:10]] == [401] * 10
    assert responses[10].status_code == 429


@pytest.mark.asyncio
async def test_unknown_session_role_is_rejected_instead_of_treated_as_student() -> None:
    database = FakeDatabase()
    token = "unrecognized-session-token"
    database["sessions"].documents.append({
        "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
        "account_type": "unknown",
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5),
    })

    assert await get_session(database, token) is None
    assert database["sessions"].documents == []
