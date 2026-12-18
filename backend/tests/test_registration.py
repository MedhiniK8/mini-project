"""Student-registration validation and persistence tests without a live MongoDB."""

from datetime import date
from typing import Any
from types import SimpleNamespace
from copy import deepcopy

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from pymongo.errors import ConnectionFailure, DuplicateKeyError

from app.config import Settings
from app.e3_persistence.mongo import get_database
from app.main import create_app


def valid_payload(**overrides: str) -> dict[str, str]:
    year = date.today().year % 100
    payload = {
        "full_name": "Asha Reddy",
        "usn": f"01fe{year:02d}bcs001",
        "email": f"01fe{year:02d}bcs001@kletech.ac.in",
        "branch": "BCS",
        "mobile_number": "9876543210",
        "password": "SecurePass123",
        "confirm_password": "SecurePass123",
    }
    return payload | overrides


class FakeCollection:
    def __init__(self) -> None:
        self.indexes: list[tuple[list[tuple[str, int]], dict[str, Any]]] = []
        self.documents: list[dict[str, Any]] = []

    async def create_index(self, keys, **options) -> str:
        self.indexes.append((keys, options))
        return options["name"]

    async def find_one(self, query: dict[str, Any], session=None) -> dict[str, Any] | None:
        for document in self.documents:
            if all(document.get(field) == value for field, value in query.items()):
                return document.copy()
        return None

    async def insert_one(self, document: dict[str, Any], session=None) -> None:
        for field in ("email", "usn"):
            if field in document and any(existing.get(field) == document[field] for existing in self.documents):
                raise DuplicateKeyError(f"duplicate {field}")
        self.documents.append(document)


class FakeDatabase:
    def __init__(self) -> None:
        self.collections = {
            "users": FakeCollection(),
            "admins": FakeCollection(),
            "account_emails": FakeCollection(),
        }
        self.client = FakeClient(self)

    def __getitem__(self, collection_name: str) -> FakeCollection:
        return self.collections.setdefault(collection_name, FakeCollection())

    @property
    def users(self) -> FakeCollection:
        return self.collections["users"]


class FakeMongoSession:
    def __init__(self, database: FakeDatabase) -> None:
        self.database = database

    async def __aenter__(self):
        self.snapshot = deepcopy({
            name: collection.documents for name, collection in self.database.collections.items()
        })
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        if exc_type is not None:
            for name, documents in self.snapshot.items():
                self.database.collections[name].documents = documents
        return False

    async def with_transaction(self, callback):
        try:
            return await callback(self)
        except Exception:
            for name, documents in self.snapshot.items():
                self.database.collections[name].documents = documents
            raise


class FakeClient:
    def __init__(self, database: FakeDatabase | None = None) -> None:
        self.database = database

    def start_session(self):
        return FakeMongoSession(self.database)


class UnavailableCollection(FakeCollection):
    async def create_index(self, keys, **options) -> str:
        raise ConnectionFailure("MongoDB connection details must not be returned")


class UnavailableClient:
    def start_session(self):
        raise ConnectionFailure("MongoDB connection details must not be returned")


class UnavailableDatabase:
    client = UnavailableClient()

    def __getitem__(self, collection_name: str) -> UnavailableCollection:
        return UnavailableCollection()


@pytest.fixture
def registration_client(settings: Settings):
    database = FakeDatabase()
    application = create_app(settings)

    async def provide_database() -> FakeDatabase:
        return database

    application.dependency_overrides[get_database] = provide_database
    with TestClient(application) as client:
        yield client, database


def test_registration_stores_argon2id_hash_without_request_index_creation(registration_client) -> None:
    client, database = registration_client
    payload = valid_payload()

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 201, response.text
    assert response.json() == {"status": "registered", "email": payload["email"]}
    assert "password" not in response.json()
    assert "confirm_password" not in response.json()
    stored = database.users.documents[0]
    assert stored["email"] == payload["email"]
    assert stored["mobile_number"] == "9876543210"
    assert stored["usn"] == payload["usn"]
    assert stored["password_hash"].startswith("$argon2id$")
    assert PasswordHasher().verify(stored["password_hash"], payload["password"])
    assert "password" not in stored
    assert "confirm_password" not in stored
    assert database.users.indexes == []


def test_registration_normalizes_usn_and_email_and_generates_institutional_address(
    registration_client,
) -> None:
    client, database = registration_client
    year = date.today().year % 100
    usn = f"01FE{year:02d}BCS001"
    payload = valid_payload(usn=f" {usn} ", email=f" {usn}@KLETECH.AC.IN ")

    response = client.post("/api/auth/register", json=payload)

    expected_email = f"{usn.lower()}@kletech.ac.in"
    assert response.status_code == 201, response.text
    assert response.json()["email"] == expected_email
    assert database.users.documents[0]["usn"] == usn.lower()
    assert database.users.documents[0]["email"] == expected_email
    assert database["account_emails"].documents[0]["email"] == expected_email


def test_registration_rejects_legacy_gmail_domain(registration_client) -> None:
    client, database = registration_client
    payload = valid_payload()
    payload["email"] = f"{payload['usn']}@gmail.com"

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    assert "@kletech.ac.in" in response.text
    assert database.users.documents == []
    assert database["account_emails"].documents == []


def test_new_registration_does_not_rewrite_existing_gmail_student(registration_client) -> None:
    client, database = registration_client
    year = date.today().year % 100
    existing = {
        "full_name": "Existing Student",
        "usn": f"01fe{year:02d}bcs001",
        "email": f"01fe{year:02d}bcs001@gmail.com",
        "branch": "BCS",
        "mobile_number": "9876543210",
        "password_hash": "existing-hash",
    }
    database.users.documents.append(deepcopy(existing))
    new_usn = f"01fe{year:02d}bcs002"

    response = client.post(
        "/api/auth/register",
        json=valid_payload(usn=new_usn, email=f"{new_usn}@kletech.ac.in"),
    )

    assert response.status_code == 201, response.text
    assert database.users.documents[0] == existing
    assert database.users.documents[0]["email"].endswith("@gmail.com")


def test_registration_returns_conflict_for_duplicate_usn_or_email(registration_client) -> None:
    client, database = registration_client
    payload = valid_payload()

    assert client.post("/api/auth/register", json=payload).status_code == 201
    response = client.post(
        "/api/auth/register",
        json=payload
        | {
            "usn": payload["usn"].upper(),
            "email": payload["email"].upper(),
        },
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "An account with this USN or generated email already exists."
    }
    assert len(database.users.documents) == 1
    assert database.users.documents[0]["usn"] == payload["usn"]
    assert database.users.documents[0]["email"] == payload["email"]


@pytest.mark.parametrize(
    ("overrides", "expected_status"),
    [
        ({"full_name": "Asha42"}, 422),
        ({"full_name": " Asha"}, 422),
        ({"full_name": "Asha "}, 422),
        ({"full_name": "Asha  Reddy"}, 422),
        ({"full_name": ".."}, 422),
        ({"full_name": "A" * 101}, 422),
        ({"usn": f"01fe{(date.today().year - 4) % 100:02d}bcs001"}, 422),
        ({"usn": f"01fe{(date.today().year + 1) % 100:02d}bcs001"}, 422),
        ({"usn": f"02fe{date.today().year % 100:02d}bcs001"}, 422),
        ({"usn": f"01fe{date.today().year % 100:02d}zzz001"}, 422),
        ({"usn": f"01fe{date.today().year % 100:02d}bcs000"}, 422),
        ({"usn": f"01fe{date.today().year % 100:02d}bcs1000"}, 422),
        ({"branch": " BCS"}, 422),
        ({"branch": "BEC"}, 422),
        ({"mobile_number": "1234567890"}, 422),
        ({"mobile_number": "+919876543210"}, 422),
        ({"mobile_number": "98765 43210"}, 422),
        ({"mobile_number": "987654321"}, 422),
        ({"mobile_number": "98765432101"}, 422),
        ({"mobile_number": "98ab543210"}, 422),
        ({"mobile_number": ""}, 422),
        ({"mobile_number": "987654321٩"}, 422),
        ({"password": "short", "confirm_password": "short"}, 422),
        ({"password": "Password1", "confirm_password": "Password2"}, 422),
        ({"password": "        ", "confirm_password": "        "}, 422),
        ({"email": "someone@example.com"}, 422),
    ],
)
def test_registration_rejects_invalid_identity_or_credentials(
    registration_client,
    overrides: dict[str, str],
    expected_status: int,
) -> None:
    client, database = registration_client

    response = client.post("/api/auth/register", json=valid_payload(**overrides))

    assert response.status_code == expected_status
    assert database.users.documents == []


@pytest.mark.parametrize("branch", ["BCS", "BCI", "BEC", "BEE", "BME", "BCV", "BAR", "BCA", "BBA", "BARC", "BBT"])
def test_registration_accepts_each_approved_branch(registration_client, branch: str) -> None:
    client, _ = registration_client
    year = date.today().year % 100
    payload = valid_payload(
        usn=f"01fe{year:02d}{branch.lower()}001",
        email=f"01fe{year:02d}{branch.lower()}001@kletech.ac.in",
        branch=branch,
    )

    assert client.post("/api/auth/register", json=payload).status_code == 201


@pytest.mark.parametrize("years_ago", range(4))
def test_registration_accepts_each_year_in_dynamic_admission_window(
    registration_client,
    years_ago: int,
) -> None:
    client, _ = registration_client
    year = (date.today().year - years_ago) % 100
    payload = valid_payload(
        usn=f"01fe{year:02d}bcs001",
        email=f"01fe{year:02d}bcs001@kletech.ac.in",
    )

    assert client.post("/api/auth/register", json=payload).status_code == 201


def test_registration_validation_error_does_not_echo_password(registration_client) -> None:
    client, _ = registration_client
    payload = valid_payload(password="        ", confirm_password="        ")

    response = client.post("/api/auth/register", json=payload)

    assert response.status_code == 422
    assert "        " not in response.text


def test_registration_allows_internal_password_spaces(registration_client) -> None:
    client, _ = registration_client

    response = client.post(
        "/api/auth/register",
        json=valid_payload(password="Secure Pass", confirm_password="Secure Pass"),
    )

    assert response.status_code == 201


def test_registration_accepts_single_letter_name_with_period(registration_client) -> None:
    client, _ = registration_client

    response = client.post(
        "/api/auth/register",
        json=valid_payload(full_name="A."),
    )

    assert response.status_code == 201


def test_registration_requires_mongodb_configuration(settings: Settings) -> None:
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/auth/register", json=valid_payload())

    assert response.status_code == 503


def test_registration_reports_database_failure_without_connection_details(settings: Settings) -> None:
    application = create_app(settings)

    async def provide_unavailable_database() -> UnavailableDatabase:
        return UnavailableDatabase()

    application.dependency_overrides[get_database] = provide_unavailable_database
    with TestClient(application) as client:
        response = client.post("/api/auth/register", json=valid_payload())

    assert response.status_code == 503
    assert response.json() == {"detail": "Registration storage is temporarily unavailable."}
    assert "connection details" not in response.text


@pytest.mark.parametrize("first_digit", ["6", "7", "8", "9"])
def test_registration_accepts_each_valid_indian_mobile_prefix(
    registration_client,
    first_digit: str,
) -> None:
    client, _ = registration_client

    response = client.post(
        "/api/auth/register",
        json=valid_payload(mobile_number=f"{first_digit}123456789"),
    )

    assert response.status_code == 201


@pytest.mark.parametrize(
    ("password", "confirm_password", "expected_status"),
    [
        ("1234567", "1234567", 422),
        ("12345678", "12345678", 201),
        ("a much longer password", "a much longer password", 201),
        ("12345678", "12345679", 422),
    ],
)
def test_registration_enforces_exact_password_policy(
    registration_client,
    password: str,
    confirm_password: str,
    expected_status: int,
) -> None:
    client, _ = registration_client

    response = client.post(
        "/api/auth/register",
        json=valid_payload(password=password, confirm_password=confirm_password),
    )

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    ("full_name", "expected_status"),
    [
        ("A.", 201),
        ("A" + ("b" * 98) + ".", 201),
        ("A", 422),
        ("A" * 101, 422),
    ],
)
def test_registration_enforces_full_name_length_boundaries(
    registration_client,
    full_name: str,
    expected_status: int,
) -> None:
    client, _ = registration_client

    response = client.post("/api/auth/register", json=valid_payload(full_name=full_name))

    assert response.status_code == expected_status


def test_registration_accepts_maximum_student_serial(registration_client) -> None:
    client, _ = registration_client
    year = date.today().year % 100
    usn = f"01fe{year:02d}barc999"

    response = client.post(
        "/api/auth/register",
        json=valid_payload(usn=usn, email=f"{usn}@kletech.ac.in", branch="BARC"),
    )

    assert response.status_code == 201
