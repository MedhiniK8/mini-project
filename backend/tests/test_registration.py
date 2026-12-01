"""Student-registration validation and persistence tests without a live MongoDB."""

from datetime import date
from typing import Any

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
        "email": f"01fe{year:02d}bcs001@gmail.com",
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

    async def insert_one(self, document: dict[str, Any]) -> None:
        for field in ("email", "usn"):
            if any(existing[field] == document[field] for existing in self.documents):
                raise DuplicateKeyError(f"duplicate {field}")
        self.documents.append(document)


class FakeDatabase:
    def __init__(self) -> None:
        self.users = FakeCollection()

    def __getitem__(self, collection_name: str) -> FakeCollection:
        assert collection_name == "users"
        return self.users


class UnavailableCollection(FakeCollection):
    async def create_index(self, keys, **options) -> str:
        raise ConnectionFailure("MongoDB connection details must not be returned")


class UnavailableDatabase:
    def __getitem__(self, collection_name: str) -> UnavailableCollection:
        assert collection_name == "users"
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


def test_registration_stores_argon2id_hash_and_unique_indexes(registration_client) -> None:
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
    assert [options["name"] for _, options in database.users.indexes] == [
        "uq_users_email",
        "uq_users_usn",
    ]
    assert all(options["unique"] for _, options in database.users.indexes)
    assert [keys for keys, _ in database.users.indexes] == [
        [("email", 1)],
        [("usn", 1)],
    ]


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
        ({"usn": f" {valid_payload()['usn']}"}, 422),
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
        ({"email": f" {valid_payload()['email']}"}, 422),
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
        email=f"01fe{year:02d}{branch.lower()}001@gmail.com",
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
        email=f"01fe{year:02d}bcs001@gmail.com",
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
        json=valid_payload(usn=usn, email=f"{usn}@gmail.com", branch="BARC"),
    )

    assert response.status_code == 201
