"""Registration OTP workflow and security tests using the transactional fake DB."""

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pymongo.errors import ConnectionFailure, OperationFailure

from app.config import Settings
from app.e3_persistence.email_outbox import content_from_event
from app.e3_persistence.index_readiness import REQUIRED_INDEXES
from app.e3_persistence.mongo import get_database
from app.e3_persistence.registration_otp import (
    RegistrationChallengeUnavailable,
    verify_registration_challenge,
)
from app.e4_communication.email_worker import deliver_email_batch
from app.main import create_app
from test_registration import FakeDatabase, valid_payload


def _settings() -> Settings:
    from cryptography.fernet import Fernet

    return Settings(
        _env_file=None,
        frontend_origin="http://localhost:5173",
        brevo_sender_email="sender@example.com",
        brevo_api_key="test-api-key",
        brevo_sender_name="CourtSide",
        email_payload_encryption_key=Fernet.generate_key().decode("ascii"),
        admin_registration_secret=SecretStr("registration-secret"),
    )


def _client(database: FakeDatabase, settings: Settings) -> TestClient:
    app = create_app(settings)

    async def provide_database():
        return database

    app.dependency_overrides[get_database] = provide_database
    return TestClient(app)


def _queued_code(database: FakeDatabase, settings: Settings, index: int = -1) -> str:
    content = content_from_event(settings, database["email_outbox"].documents[index])
    match = re.search(r"registration: (\d{6})", content.text)
    assert match is not None
    return match.group(1)


def _admin_payload(email="admin@example.com", secret="registration-secret"):
    return {
        "full_name": "Admin User",
        "email": email,
        "mobile_number": "9876543210",
        "password": "SecureAdmin123",
        "confirm_password": "SecureAdmin123",
        "registration_secret": secret,
    }


@pytest.mark.parametrize(
    ("missing_setting", "expected_log_category"),
    [
        ("brevo_api_key", "brevo_configuration_incomplete"),
        ("brevo_sender_email", "brevo_configuration_incomplete"),
        ("brevo_sender_name", "brevo_configuration_incomplete"),
    ],
)
def test_student_registration_returns_503_without_complete_brevo_configuration(
    missing_setting, expected_log_category, caplog
):
    database = FakeDatabase()
    settings = _settings().model_copy(update={missing_setting: None})

    with _client(database, settings) as client:
        response = client.post("/api/auth/register", json=valid_payload())

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Registration email service is unavailable."
    }
    assert f"category={expected_log_category}" in caplog.text
    assert database["registration_challenges"].documents == []
    assert database["email_outbox"].documents == []


@pytest.mark.parametrize(
    ("encryption_key", "expected_log_category"),
    [
        (None, "otp_digest_key_missing"),
        ("not-a-valid-fernet-key", "otp_digest_key_invalid"),
        ("YWJj", "payload_encryption_key_invalid"),
    ],
)
def test_student_registration_returns_503_without_usable_email_encryption_key(
    encryption_key, expected_log_category, caplog
):
    database = FakeDatabase()
    settings = _settings().model_copy(
        update={
            "email_payload_encryption_key": (
                SecretStr(encryption_key) if encryption_key is not None else None
            )
        }
    )

    with _client(database, settings) as client:
        response = client.post("/api/auth/register", json=valid_payload())

    assert response.status_code == 503
    assert response.json() == {
        "detail": "Registration email service is unavailable."
    }
    assert f"category={expected_log_category}" in caplog.text
    assert database["registration_challenges"].documents == []
    assert database["email_outbox"].documents == []


def test_student_registration_logs_rate_limit_database_failure_without_details(
    monkeypatch, caplog
):
    database = FakeDatabase()
    settings = _settings()

    async def fail_rate_limit(*_args, **_kwargs):
        raise ConnectionFailure("private database connection details")

    monkeypatch.setattr("app.e4_communication.routes.check_rate_limit", fail_rate_limit)
    with _client(database, settings) as client:
        response = client.post("/api/auth/register", json=valid_payload())

    assert response.status_code == 503
    assert "category=mongodb_operation_failed" in caplog.text
    assert "stage=rate_limit_ip" in caplog.text
    assert "ConnectionFailure" in caplog.text
    assert "private database connection details" not in caplog.text
    assert valid_payload()["email"] not in caplog.text
    assert database["registration_challenges"].documents == []


@pytest.mark.asyncio
async def test_student_and_admin_otp_and_resend_are_delivered_through_brevo_mock():
    database = FakeDatabase()
    settings = _settings()
    delivered = []

    async def brevo_handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.brevo.com/v3/smtp/email"
        assert request.headers["api-key"] == "test-api-key"
        delivered.append(json.loads(request.content))
        return httpx.Response(201, json={"messageId": f"mock-{len(delivered)}"}, request=request)

    api_client = httpx.AsyncClient(transport=httpx.MockTransport(brevo_handler))
    with _client(database, settings) as client:
        student = client.post("/api/auth/register", json=valid_payload())
        admin = client.post(
            "/api/admin/register",
            headers={"Origin": settings.frontend_origin},
            json=_admin_payload(),
        )
        assert student.status_code == admin.status_code == 202

        challenges = database["registration_challenges"].documents
        assert len(challenges) == 2
        for challenge in challenges:
            challenge["last_sent_at"] = datetime.now(timezone.utc) - timedelta(seconds=61)

        student_resend = client.post(
            "/api/auth/register/resend",
            json={"challenge_id": student.json()["challenge_id"]},
        )
        admin_resend = client.post(
            "/api/admin/register/resend",
            headers={"Origin": settings.frontend_origin},
            json={"challenge_id": admin.json()["challenge_id"]},
        )
        assert student_resend.status_code == admin_resend.status_code == 200

    assert len(database["email_outbox"].documents) == 4
    async def no_exhausted_events(_query, _update):
        from types import SimpleNamespace

        return SimpleNamespace(modified_count=0)

    database["email_outbox"].update_many = no_exhausted_events
    assert await deliver_email_batch(database, settings, client=api_client) == 4
    await api_client.aclose()

    assert len(delivered) == 4
    recipients = [message["to"][0]["email"] for message in delivered]
    assert recipients.count(valid_payload()["email"]) == 2
    assert recipients.count("admin@example.com") == 2
    for message in delivered:
        assert "registration:" in message["textContent"]
        assert "5 minutes" in message["textContent"]
        assert message["sender"] == {"name": "CourtSide", "email": "sender@example.com"}


def test_student_account_is_created_only_after_valid_otp_and_code_is_single_use(caplog):
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        start = client.post("/api/auth/register", json=valid_payload())
        assert start.status_code == 202
        challenge_id = start.json()["challenge_id"]
        challenge = database["registration_challenges"].documents[0]
        outbox_event = database["email_outbox"].documents[0]
        content = content_from_event(settings, outbox_event)

        assert database.users.documents == []
        assert database["sessions"].documents == []
        assert "password_hash" in challenge["registration"]
        assert "password" not in challenge["registration"]
        assert "confirm_password" not in challenge["registration"]
        assert "SecurePass123" not in str(challenge)
        assert outbox_event["payload_encrypted"] is True
        assert outbox_event["category"] == "registration_otp"
        assert "SecurePass123" not in content.text
        assert start.json().get("otp") is None

        otp = _queued_code(database, settings)
        assert otp not in caplog.text
        verified = client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": otp},
        )
        assert verified.status_code == 200, verified.text
        assert verified.json() == {
            "status": "registered",
            "email": valid_payload()["email"],
        }
        assert database.users.documents[0]["email"].endswith("@kletech.ac.in")
        assert database.users.documents[0]["password_hash"].startswith("$argon2id$")
        assert database["sessions"].documents == []
        assert database["registration_challenges"].documents == []
        assert otp not in caplog.text

        reused = client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": otp},
        )
        assert reused.status_code == 400


def test_invalid_otp_counts_attempts_and_expired_otp_does_not_create_account():
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        start = client.post("/api/auth/register", json=valid_payload())
        challenge_id = start.json()["challenge_id"]
        correct_code = _queued_code(database, settings)
        wrong_code = "000000" if correct_code != "000000" else "000001"
        for attempt in range(5):
            response = client.post(
                "/api/auth/register/verify",
                json={"challenge_id": challenge_id, "otp": wrong_code},
            )
            assert response.status_code == 400
            assert wrong_code not in response.text
            assert database["registration_challenges"].documents[0]["attempts"] == attempt + 1
        assert database.users.documents == []
        assert client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": correct_code},
        ).status_code == 400

        challenge = database["registration_challenges"].documents[0]
        challenge["last_sent_at"] = datetime.now(timezone.utc) - timedelta(seconds=61)
        resent = client.post(
            "/api/auth/register/resend", json={"challenge_id": challenge_id}
        )
        assert resent.status_code == 200
        assert challenge["attempts"] == 0
        new_code = _queued_code(database, settings)
        assert new_code != _queued_code(database, settings, 0)

        challenge["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
        expired = client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": new_code},
        )
        assert expired.status_code == 400
        assert database.users.documents == []


def test_resend_cooldown_and_replacement_invalidate_previous_code():
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        start = client.post("/api/auth/register", json=valid_payload())
        challenge_id = start.json()["challenge_id"]
        old_code = _queued_code(database, settings)
        cooldown = client.post(
            "/api/auth/register/resend", json={"challenge_id": challenge_id}
        )
        assert cooldown.status_code == 200
        assert cooldown.json() == {"status": "accepted", "expires_in_seconds": 300, "resend_after_seconds": 60}
        assert len(database["email_outbox"].documents) == 1

        database["registration_challenges"].documents[0]["last_sent_at"] -= timedelta(
            seconds=61
        )
        resent = client.post(
            "/api/auth/register/resend", json={"challenge_id": challenge_id}
        )
        assert resent.status_code == 200
        new_code = _queued_code(database, settings)
        assert new_code != old_code
        old_verification = client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": old_code},
        )
        assert old_verification.status_code == 400
        valid = client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": new_code},
        )
        assert valid.status_code == 200


def test_expired_pending_registration_can_be_retried():
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        first = client.post("/api/auth/register", json=valid_payload())
        assert first.status_code == 202
        database["registration_challenges"].documents[0]["expires_at"] = (
            datetime.now(timezone.utc) - timedelta(seconds=1)
        )
        retry = client.post("/api/auth/register", json=valid_payload())
        assert retry.status_code == 202, retry.text
        assert retry.json()["challenge_id"] != first.json()["challenge_id"]
        assert len(database["registration_challenges"].documents) == 1


def test_registration_key_id_mismatch_does_not_consume_attempt_and_restoration_works():
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        start = client.post("/api/auth/register", json=valid_payload())
        challenge_id = start.json()["challenge_id"]
        otp = _queued_code(database, settings)

    unavailable_settings = settings.model_copy(
        update={"email_payload_encryption_key_id": "rotated-key"}
    )
    with _client(database, unavailable_settings) as unavailable_client:
        deferred = unavailable_client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": otp},
        )
        missing_verify = unavailable_client.post(
            "/api/auth/register/verify",
            json={"challenge_id": "abcdefabcdefabcdefabcdef", "otp": otp},
        )
        deferred_resend = unavailable_client.post(
            "/api/auth/register/resend", json={"challenge_id": challenge_id}
        )
        missing_resend = unavailable_client.post(
            "/api/auth/register/resend",
            json={"challenge_id": "abcdefabcdefabcdefabcdef"},
        )
    assert deferred.status_code == missing_verify.status_code == 400
    assert deferred.json() == missing_verify.json()
    assert deferred_resend.status_code == missing_resend.status_code == 200
    assert deferred_resend.json() == missing_resend.json()
    assert database["registration_challenges"].documents[0]["attempts"] == 0
    assert database["registration_challenges"].documents[0]["generation"] == 1
    assert len(database["email_outbox"].documents) == 1
    assert database.users.documents == []

    with _client(database, settings) as restored_client:
        restored = restored_client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": otp},
        )
    assert restored.status_code == 200
    assert len(database.users.documents) == 1


def test_admin_duplicate_start_responses_are_indistinguishable():
    database = FakeDatabase()
    settings = _settings()
    headers = {"Origin": settings.frontend_origin}
    with _client(database, settings) as client:
        new = client.post("/api/admin/register", headers=headers, json=_admin_payload())
        duplicate = client.post("/api/admin/register", headers=headers, json=_admin_payload())

    assert new.status_code == duplicate.status_code == 202
    assert duplicate.json() | {"challenge_id": new.json()["challenge_id"]} == new.json()
    assert len(database["registration_challenges"].documents) == 1
    assert len(database["email_outbox"].documents) == 1


def test_admin_verify_errors_have_identical_public_response():
    database = FakeDatabase()
    settings = _settings()
    headers = {"Origin": settings.frontend_origin}
    with _client(database, settings) as client:
        start = client.post("/api/admin/register", headers=headers, json=_admin_payload())
        challenge_id = start.json()["challenge_id"]
        otp = _queued_code(database, settings)
        challenge = database["registration_challenges"].documents[0]
        wrong_otp = f"{(int(otp) + 1) % 1_000_000:06d}"

        invalid = client.post(
            "/api/admin/register/verify", headers=headers,
            json={"challenge_id": challenge_id, "otp": wrong_otp},
        )
        missing = client.post(
            "/api/admin/register/verify", headers=headers,
            json={"challenge_id": "abcdefabcdefabcdefabcdef", "otp": otp},
        )
        unavailable_settings = settings.model_copy(
            update={"email_payload_encryption_key_id": "rotated-key"}
        )
        with _client(database, unavailable_settings) as unavailable_client:
            key_unavailable = unavailable_client.post(
                "/api/admin/register/verify", headers=headers,
                json={"challenge_id": challenge_id, "otp": otp},
            )
        assert challenge["attempts"] == 1
        assert len(database["email_outbox"].documents) == 1
        challenge = database["registration_challenges"].documents[0]
        challenge["attempts"] = 5
        exhausted = client.post(
            "/api/admin/register/verify", headers=headers,
            json={"challenge_id": challenge_id, "otp": otp},
        )
        challenge = database["registration_challenges"].documents[0]
        challenge["attempts"] = 0
        challenge["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
        expired = client.post(
            "/api/admin/register/verify", headers=headers,
            json={"challenge_id": challenge_id, "otp": otp},
        )
        challenge["expires_at"] = datetime.now(timezone.utc) + timedelta(minutes=5)
        database["admins"].documents.append({"email": "admin@example.com"})
        conflict = client.post(
            "/api/admin/register/verify", headers=headers,
            json={"challenge_id": challenge_id, "otp": otp},
        )

    responses = (invalid, missing, key_unavailable, exhausted, expired, conflict)
    assert [response.status_code for response in responses] == [400] * len(responses)
    assert {response.json()["detail"] for response in responses} == {
        "Verification code is invalid or expired."
    }


def test_admin_resend_ineligible_states_share_response_and_do_not_queue_email():
    database = FakeDatabase()
    settings = _settings()
    headers = {"Origin": settings.frontend_origin}
    with _client(database, settings) as client:
        start = client.post("/api/admin/register", headers=headers, json=_admin_payload())
        challenge_id = start.json()["challenge_id"]
        challenge = database["registration_challenges"].documents[0]
        initial_outbox_count = len(database["email_outbox"].documents)

        cooldown = client.post(
            "/api/admin/register/resend", headers=headers,
            json={"challenge_id": challenge_id},
        )
        missing = client.post(
            "/api/admin/register/resend", headers=headers,
            json={"challenge_id": "abcdefabcdefabcdefabcdef"},
        )
        unavailable_settings = settings.model_copy(
            update={"email_payload_encryption_key_id": "rotated-key"}
        )
        with _client(database, unavailable_settings) as unavailable_client:
            key_unavailable = unavailable_client.post(
                "/api/admin/register/resend", headers=headers,
                json={"challenge_id": challenge_id},
            )
        challenge["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
        expired = client.post(
            "/api/admin/register/resend", headers=headers,
            json={"challenge_id": challenge_id},
        )

    responses = (cooldown, missing, key_unavailable, expired)
    assert {response.status_code for response in responses} == {200}
    assert all(response.json() == responses[0].json() for response in responses)
    assert len(database["email_outbox"].documents) == initial_outbox_count
    assert challenge["attempts"] == 0
    assert challenge["generation"] == 1


def test_otp_is_bound_to_purpose_and_concurrent_student_verification_is_single_use():
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        start = client.post("/api/auth/register", json=valid_payload())
        challenge_id = start.json()["challenge_id"]
        otp = _queued_code(database, settings)
        wrong_purpose = client.post(
            "/api/admin/register/verify",
            headers={"Origin": settings.frontend_origin},
            json={"challenge_id": challenge_id, "otp": otp},
        )
        assert wrong_purpose.status_code == 400

    async def verify_twice():
        results = await asyncio.gather(
            *(
                verify_registration_challenge(
                    database,
                    settings,
                    purpose="student_registration",
                    challenge_id=challenge_id,
                    otp=otp,
                    session_lifetime_seconds=3600,
                )
                for _ in range(2)
            ),
            return_exceptions=True,
        )
        assert sum(isinstance(item, dict) for item in results) == 1
        assert sum(isinstance(item, RegistrationChallengeUnavailable) for item in results) == 1

    asyncio.run(verify_twice())
    assert len(database.users.documents) == 1


def test_admin_secret_is_required_and_admin_account_and_session_wait_for_otp():
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        bad_secret = client.post(
            "/api/admin/register",
            headers={"Origin": settings.frontend_origin},
            json=_admin_payload(secret="wrong"),
        )
        assert bad_secret.status_code == 403
        assert database["registration_challenges"].documents == []

        start = client.post(
            "/api/admin/register",
            headers={"Origin": settings.frontend_origin},
            json=_admin_payload(),
        )
        assert start.status_code == 202, start.text
        challenge = database["registration_challenges"].documents[0]
        assert challenge["purpose"] == "admin_registration"
        assert challenge["email"] == "admin@example.com"
        assert "registration_secret" not in challenge["registration"]
        assert "password" not in challenge["registration"]
        assert database["admins"].documents == []
        assert database["sessions"].documents == []

        otp = _queued_code(database, settings)
        verified = client.post(
            "/api/admin/register/verify",
            headers={"Origin": settings.frontend_origin},
            json={"challenge_id": start.json()["challenge_id"], "otp": otp},
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["user"]["email"] == "admin@example.com"
        assert len(database["admins"].documents) == 1
        assert len(database["sessions"].documents) == 1
        assert client.get("/api/admin/me").status_code == 200


def test_admin_registration_rejects_student_email_and_enqueue_failure_rolls_back(monkeypatch):
    database = FakeDatabase()
    settings = _settings()
    database.users.documents.append({"email": "admin@example.com", "usn": "legacy"})
    with _client(database, settings) as client:
        duplicate = client.post(
            "/api/admin/register",
            headers={"Origin": settings.frontend_origin},
            json=_admin_payload(),
        )
        assert duplicate.status_code == 202
        assert duplicate.json()["status"] == "verification_required"
        assert database["registration_challenges"].documents == []

    database = FakeDatabase()
    from app.e3_persistence import registration_otp

    async def fail_enqueue(*_args, **_kwargs):
        raise OperationFailure("private persistence detail")

    monkeypatch.setattr(registration_otp, "enqueue_email", fail_enqueue)
    with _client(database, settings) as client:
        failed = client.post("/api/auth/register", json=valid_payload())
    assert failed.status_code == 503
    assert "private persistence detail" not in failed.text
    assert database["registration_challenges"].documents == []
    assert database["email_outbox"].documents == []
    assert database.users.documents == []


def test_admin_otp_attempt_limit_resend_and_expiry():
    database = FakeDatabase()
    settings = _settings()
    headers = {"Origin": settings.frontend_origin}
    with _client(database, settings) as client:
        start = client.post("/api/admin/register", headers=headers, json=_admin_payload())
        challenge_id = start.json()["challenge_id"]
        initial_code = _queued_code(database, settings)
        wrong_code = "999999" if initial_code != "999999" else "999998"
        for _ in range(5):
            failed = client.post(
                "/api/admin/register/verify",
                headers=headers,
                json={"challenge_id": challenge_id, "otp": wrong_code},
            )
            assert failed.status_code == 400
        assert database["registration_challenges"].documents[0]["attempts"] == 5
        assert database["admins"].documents == []
        assert database["sessions"].documents == []
        assert client.post(
            "/api/admin/register/resend",
            headers=headers,
            json={"challenge_id": challenge_id},
        ).status_code == 200

        challenge = database["registration_challenges"].documents[0]
        challenge["last_sent_at"] -= timedelta(seconds=61)
        resent = client.post(
            "/api/admin/register/resend",
            headers=headers,
            json={"challenge_id": challenge_id},
        )
        assert resent.status_code == 200
        assert challenge["attempts"] == 0
        new_code = _queued_code(database, settings)
        assert new_code != initial_code

        challenge["expires_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
        expired = client.post(
            "/api/admin/register/verify",
            headers=headers,
            json={"challenge_id": challenge_id, "otp": new_code},
        )
        assert expired.status_code == 400
        assert database["admins"].documents == []
        assert database["sessions"].documents == []


def test_registration_start_is_rate_limited_by_email_and_ip():
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        first = client.post("/api/auth/register", json=valid_payload())
        assert first.status_code == 202
        responses = [client.post("/api/auth/register", json=valid_payload()) for _ in range(5)]
        assert all(response.status_code in {202, 429} for response in responses)
        assert responses[-1].status_code == 429


def test_duplicate_student_start_verify_and_resend_responses_do_not_disclose_account_state(
    caplog,
):
    caplog.set_level("INFO")
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        first = client.post("/api/auth/register", json=valid_payload())
        assert first.status_code == 202
        first_challenge = first.json()
        code = _queued_code(database, settings)
        duplicate = client.post("/api/auth/register", json=valid_payload())
        assert duplicate.status_code == first.status_code
        assert set(duplicate.json()) == set(first_challenge)
        assert duplicate.json()["status"] == first_challenge["status"]
        assert duplicate.json()["challenge_id"] != first_challenge["challenge_id"]
        assert database.users.documents == []
        assert len(database["registration_challenges"].documents) == 1

        wrong_code = "000000" if code != "000000" else "000001"
        verification_responses = [
            client.post(
                "/api/auth/register/verify",
                json={"challenge_id": challenge_id, "otp": wrong_code},
            )
            for challenge_id in (first_challenge["challenge_id"], duplicate.json()["challenge_id"])
        ]
        assert [response.status_code for response in verification_responses] == [400, 400]
        assert verification_responses[0].json() == verification_responses[1].json()

        resend_responses = [
            client.post("/api/auth/register/resend", json={"challenge_id": challenge_id})
            for challenge_id in (first_challenge["challenge_id"], duplicate.json()["challenge_id"])
        ]
        assert [response.status_code for response in resend_responses] == [200, 200]
        assert resend_responses[0].json() == resend_responses[1].json()

        assert client.post(
            "/api/auth/register/verify",
            json={"challenge_id": first_challenge["challenge_id"], "otp": code},
        ).status_code == 200
        registered_duplicate = client.post("/api/auth/register", json=valid_payload())
        assert registered_duplicate.status_code == first.status_code
        assert registered_duplicate.json() | {"challenge_id": first_challenge["challenge_id"]} == first_challenge
        assert len(database.users.documents) == 1
        assert database["registration_challenges"].documents == []

    assert "category=registration_conflict" in caplog.text
    assert "category=resend_challenge_unavailable" in caplog.text
    assert valid_payload()["email"] not in caplog.text
    assert code not in caplog.text


def test_student_verification_race_conflict_uses_generic_response():
    database = FakeDatabase()
    settings = _settings()
    with _client(database, settings) as client:
        start = client.post("/api/auth/register", json=valid_payload())
        challenge_id = start.json()["challenge_id"]
        otp = _queued_code(database, settings)
        payload = valid_payload()
        database.users.documents.append(
            {
                "_id": "raced-account",
                "usn": payload["usn"],
                "email": payload["email"],
            }
        )

        response = client.post(
            "/api/auth/register/verify",
            json={"challenge_id": challenge_id, "otp": otp},
        )

    assert response.status_code == 400
    assert response.json() == {"detail": "Verification code is invalid or expired."}
    assert len(database.users.documents) == 1


def test_pending_registration_collection_has_unique_email_and_ttl_indexes():
    definitions = {
        spec.name: spec
        for spec in REQUIRED_INDEXES
        if spec.collection == "registration_challenges"
    }
    assert definitions["uq_registration_challenges_email"].unique is True
    assert definitions["ttl_registration_challenges_expiry"].keys == (("expires_at", 1),)
    assert definitions["ttl_registration_challenges_expiry"].expire_after_seconds == 0
