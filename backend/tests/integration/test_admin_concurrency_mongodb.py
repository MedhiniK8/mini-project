import asyncio
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from bson import ObjectId
from cryptography.fernet import Fernet
from pymongo import AsyncMongoClient
from pymongo.errors import BulkWriteError, DuplicateKeyError

from app.config import Settings
from app.contracts.booking import BookingRequest, TimeInterval
from app.contracts.registration import RegistrationRequest
from app.e3_persistence.admin_accounts import AdminEmailConflict, register_admin
from app.e3_persistence.bookings import BookingBlocked, cancel_booking, create_booking
from app.e3_persistence.email_outbox import content_from_event
from app.e3_persistence.facility import (
    FacilityConfigurationConflict,
    add_admin_block,
    cancel_admin_block,
)
from app.e3_persistence.index_readiness import initialize_database_indexes
from app.e3_persistence.registration import create_student, generated_student_email
from app.e3_persistence import bookings as booking_persistence
from app.e3_persistence import facility as facility_persistence


MONGODB_URI = os.getenv("TEST_MONGODB_URI")
pytestmark = pytest.mark.skipif(
    not MONGODB_URI,
    reason="Set TEST_MONGODB_URI to a disposable local replica-set MongoDB URI.",
)


def _require_local_uri(uri: str) -> None:
    hostname = urlsplit(uri).hostname
    if hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Integration tests are restricted to local MongoDB hosts.")


async def _require_local_replica_set(client: AsyncMongoClient) -> None:
    hello = await client.admin.command("hello")
    if not hello.get("setName"):
        pytest.skip("A local MongoDB replica set is required for transaction tests.")


async def _seed_court(database) -> tuple[str, str]:
    court_id = str(uuid4())
    sport_id = str(uuid4())
    await database["sports"].insert_one(
        {
            "sport_id": sport_id,
            "name": "Basketball",
            "active": True,
            "min_players": 1,
            "max_players": 4,
            "configuration_revision": 0,
        }
    )
    await database["courts"].insert_one(
        {
            "court_id": court_id,
            "sport_id": sport_id,
            "court_number": 1,
            "court_name": "Main Court",
            "active": True,
            "capacity": 4,
            "timezone": "UTC",
            "configuration_revision": 0,
        }
    )
    await database["court_operating_hours"].insert_many(
        [
            {
                "court_id": court_id,
                "weekday": weekday,
                "opens_at": "00:00",
                "closes_at": "23:59",
            }
            for weekday in range(7)
        ]
    )
    return court_id, sport_id


def _future_interval() -> TimeInterval:
    start = (datetime.now(timezone.utc) + timedelta(days=3)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    return TimeInterval(start=start, end=start + timedelta(minutes=30))


def _booking_request(court_id: str, interval: TimeInterval) -> BookingRequest:
    return BookingRequest.model_validate(
        {
            "court_id": court_id,
            "interval": {
                "start": interval.start.isoformat(),
                "end": interval.end.isoformat(),
            },
            "player_count": 2,
        }
    )


def _booking_email_settings() -> Settings:
    return Settings(
        _env_file=None,
        email_payload_encryption_key=Fernet.generate_key().decode("ascii"),
    )


def _wait_once_per_task(barrier: asyncio.Barrier):
    seen: set[asyncio.Task] = set()

    async def wait() -> None:
        task = asyncio.current_task()
        if task is not None and task not in seen:
            seen.add(task)
            await barrier.wait()

    return wait


@pytest.mark.asyncio
async def test_booking_emails_are_transactional_and_cancellation_is_idempotent(
    monkeypatch,
) -> None:
    _require_local_uri(MONGODB_URI)
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database = client[f"test_booking_email_notifications_{uuid4().hex}"]
    settings = _booking_email_settings()
    student = {
        "full_name": "CourtSide Student",
        "email": "courtside.student@example.com",
    }
    try:
        await _require_local_replica_set(client)
        await initialize_database_indexes(database)
        court_id, _ = await _seed_court(database)
        interval = _future_interval()
        request = _booking_request(court_id, interval)
        booking = await create_booking(
            database,
            request,
            "booking-email-student",
            "booking-email-confirmation",
            student=student,
            settings=settings,
        )

        confirmation = await database["email_outbox"].find_one(
            {"event_key": f"booking-confirmation:{booking['booking_id']}"}
        )
        assert confirmation is not None
        assert confirmation["category"] == "booking_confirmation"
        assert confirmation["payload_encrypted"] is True
        confirmation_content = content_from_event(settings, confirmation)
        assert booking["reference"] in confirmation_content.text
        assert "booking is confirmed" in confirmation_content.text.lower()
        assert "Basketball" in confirmation_content.text
        assert "Court 1 - Main Court" in confirmation_content.text

        duplicate_request = await create_booking(
            database,
            request,
            "booking-email-student",
            "booking-email-confirmation",
            student=student,
            settings=settings,
        )
        assert duplicate_request["booking_id"] == booking["booking_id"]
        assert (
            await database["email_outbox"].count_documents(
                {"event_key": f"booking-confirmation:{booking['booking_id']}"}
            )
            == 1
        )

        try:
            await create_booking(
                database,
                request,
                "conflicting-booking-student",
                "booking-email-conflict",
                student=student,
                settings=settings,
            )
        except (BulkWriteError, DuplicateKeyError):
            pass
        else:
            raise AssertionError("Overlapping booking unexpectedly succeeded.")
        assert await database["email_outbox"].count_documents(
            {"category": "booking_confirmation"}
        ) == 1

        cancellations = await asyncio.gather(
            cancel_booking(
                database,
                booking["booking_id"],
                "booking-email-student",
                student=student,
                settings=settings,
            ),
            cancel_booking(
                database,
                booking["booking_id"],
                "booking-email-student",
                student=student,
                settings=settings,
            ),
        )
        assert all(result["status"] == "cancelled" for result in cancellations)
        cancellation = await database["email_outbox"].find_one(
            {"event_key": f"booking-cancellation:{booking['booking_id']}"}
        )
        assert cancellation is not None
        assert cancellation["category"] == "booking_cancellation"
        cancellation_content = content_from_event(settings, cancellation)
        assert booking["reference"] in cancellation_content.text
        assert "booking has been cancelled" in cancellation_content.text.lower()
        assert await database["email_outbox"].count_documents(
            {"category": "booking_cancellation"}
        ) == 1

        next_interval = TimeInterval(
            start=interval.start + timedelta(days=1),
            end=interval.end + timedelta(days=1),
        )
        original_enqueue = booking_persistence.enqueue_booking_confirmation_email

        async def enqueue_then_fail(*args, **kwargs):
            await original_enqueue(*args, **kwargs)
            raise RuntimeError("Simulated failure after outbox insertion.")

        monkeypatch.setattr(
            booking_persistence,
            "enqueue_booking_confirmation_email",
            enqueue_then_fail,
        )
        with pytest.raises(RuntimeError, match="Simulated failure"):
            await create_booking(
                database,
                _booking_request(court_id, next_interval),
                "booking-email-rollback-student",
                "booking-email-rollback",
                student=student,
                settings=settings,
            )

        assert (
            await database["bookings"].count_documents(
                {"idempotency_key": "booking-email-rollback"}
            )
            == 0
        )
        assert await database["email_outbox"].count_documents(
            {"category": "booking_confirmation"}
        ) == 1

        monkeypatch.setattr(
            booking_persistence,
            "enqueue_booking_confirmation_email",
            original_enqueue,
        )
        rollback_booking = await create_booking(
            database,
            _booking_request(court_id, next_interval),
            "booking-email-cancel-rollback-student",
            "booking-email-cancel-rollback",
            student=student,
            settings=settings,
        )
        original_cancel_enqueue = booking_persistence.enqueue_booking_cancellation_email

        async def cancel_enqueue_then_fail(*args, **kwargs):
            await original_cancel_enqueue(*args, **kwargs)
            raise RuntimeError("Simulated cancellation failure after outbox insertion.")

        monkeypatch.setattr(
            booking_persistence,
            "enqueue_booking_cancellation_email",
            cancel_enqueue_then_fail,
        )
        with pytest.raises(RuntimeError, match="Simulated cancellation failure"):
            await cancel_booking(
                database,
                rollback_booking["booking_id"],
                "booking-email-cancel-rollback-student",
                student=student,
                settings=settings,
            )
        persisted_booking = await database["bookings"].find_one(
            {"booking_id": rollback_booking["booking_id"]}
        )
        assert persisted_booking["status"] == "confirmed"
        assert await database["email_outbox"].count_documents(
            {"category": "booking_cancellation"}
        ) == 1
    finally:
        await client.drop_database(database.name)
        await client.close()


@pytest.mark.asyncio
async def test_concurrent_student_and_admin_registration_reserve_email_once() -> None:
    _require_local_uri(MONGODB_URI)
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database = client[f"test_admin_module_{uuid4().hex}"]
    try:
        await _require_local_replica_set(client)
        await initialize_database_indexes(database)
        year = datetime.now().year % 100
        usn = f"01fe{year:02d}bcs001"
        email = generated_student_email(usn)
        student = RegistrationRequest.model_validate(
            {
                "full_name": "Asha Reddy",
                "usn": usn,
                "email": email,
                "branch": "BCS",
                "mobile_number": "9876543210",
                "password": "SecurePass123",
                "confirm_password": "SecurePass123",
            }
        )

        async def student_attempt() -> str:
            try:
                await create_student(database, student)
                return "created"
            except DuplicateKeyError:
                return "conflict"

        async def admin_attempt() -> str:
            try:
                await register_admin(
                    database,
                    "Admin User",
                    email.upper(),
                    "9876543211",
                    "AdminPass123",
                )
                return "created"
            except AdminEmailConflict:
                return "conflict"

        results = await asyncio.gather(student_attempt(), admin_attempt())

        assert sorted(results) == ["conflict", "created"]
        assert await database["account_emails"].count_documents({"email": email}) == 1
        assert await database["users"].count_documents({"email": email}) + await database[
            "admins"
        ].count_documents({"email": email}) == 1
    finally:
        await client.drop_database(database.name)
        await client.close()


@pytest.mark.asyncio
async def test_concurrent_block_cancellation_and_booking_preserve_unrelated_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_local_uri(MONGODB_URI)
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database = client[f"test_admin_module_{uuid4().hex}"]
    try:
        await _require_local_replica_set(client)
        await initialize_database_indexes(database)
        court_id = str(uuid4())
        sport_id = str(uuid4())
        await database["sports"].insert_one(
            {
                "sport_id": sport_id,
                "active": True,
                "min_players": 1,
                "max_players": 4,
                "configuration_revision": 0,
            }
        )
        await database["courts"].insert_one(
            {
                "court_id": court_id,
                "sport_id": sport_id,
                "active": True,
                "capacity": 4,
                "timezone": "UTC",
                "configuration_revision": 0,
            }
        )
        await database["court_operating_hours"].insert_many(
            [
                {
                    "court_id": court_id,
                    "weekday": weekday,
                    "opens_at": "00:00",
                    "closes_at": "23:59",
                }
                for weekday in range(7)
            ]
        )

        start = (datetime.now(timezone.utc) + timedelta(days=2)).replace(
            hour=9, minute=0, second=0, microsecond=0
        )
        end = start + timedelta(minutes=30)
        block_id = await add_admin_block(
            database,
            court_id,
            BookingRequest.model_validate(
                {
                    "court_id": court_id,
                    "interval": {"start": start.isoformat(), "end": end.isoformat()},
                    "player_count": 2,
                }
            ).interval,
        )

        marker_id = "unrelated-confirmed-booking"
        marker_claim = {
            "court_id": court_id,
            "slot_date": "2099-01-01",
            "minute_index": 1,
            "booking_id": marker_id,
        }
        marker_allocation = {
            "equipment_id": str(uuid4()),
            "slot_date": "2099-01-01",
            "minute_index": 1,
            "unit_index": 0,
            "booking_id": marker_id,
        }
        await database["bookings"].insert_one(
            {
                "booking_id": marker_id,
                "user_id": "unrelated-student",
                "idempotency_key": "unrelated-key",
                "status": "confirmed",
                "start": datetime(2099, 1, 1, tzinfo=timezone.utc),
                "end": datetime(2099, 1, 1, 1, tzinfo=timezone.utc),
            }
        )
        await database["slot_claims"].insert_one(marker_claim)
        await database["equipment_allocations"].insert_one(marker_allocation)

        booking_request = BookingRequest.model_validate(
            {
                "court_id": court_id,
                "interval": {"start": start.isoformat(), "end": end.isoformat()},
                "player_count": 2,
            }
        )
        barrier = asyncio.Barrier(2)
        wait = _wait_once_per_task(barrier)
        original_check = booking_persistence._check_booking_configuration
        original_bump = facility_persistence._bump_revision

        async def synchronized_check(db, request, session=None):
            if session is not None:
                await wait()
            return await original_check(db, request, session=session)

        async def synchronized_bump(db, collection_name, *args, **kwargs):
            if collection_name == "courts":
                await wait()
            return await original_bump(db, collection_name, *args, **kwargs)

        monkeypatch.setattr(booking_persistence, "_check_booking_configuration", synchronized_check)
        monkeypatch.setattr(facility_persistence, "_bump_revision", synchronized_bump)

        async def attempt_booking():
            try:
                return await create_booking(
                    database,
                    booking_request,
                    "concurrent-student",
                    "cancel-race-idempotency-key",
                    student={
                        "full_name": "Concurrent Student",
                        "email": "concurrent.student@example.com",
                    },
                    settings=_booking_email_settings(),
                )
            except BookingBlocked:
                return None

        booking_result, _ = await asyncio.gather(
            attempt_booking(),
            cancel_admin_block(database, block_id, ObjectId()),
        )

        block = await database["admin_blocks"].find_one({"block_id": block_id})
        assert block["status"] == "cancelled"
        if booking_result is not None:
            assert booking_result["status"] == "confirmed"
            assert await database["slot_claims"].count_documents(
                {"booking_id": booking_result["booking_id"]}
            ) > 0
        assert await database["bookings"].find_one({"booking_id": marker_id}) is not None
        assert await database["slot_claims"].find_one(marker_claim) is not None
        assert await database["equipment_allocations"].find_one(marker_allocation) is not None
    finally:
        await client.drop_database(database.name)
        await client.close()


@pytest.mark.asyncio
async def test_booking_and_block_creation_are_serialized_by_court_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_local_uri(MONGODB_URI)
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database = client[f"test_admin_module_{uuid4().hex}"]
    try:
        await _require_local_replica_set(client)
        await initialize_database_indexes(database)
        court_id, _ = await _seed_court(database)
        interval = _future_interval()
        barrier = asyncio.Barrier(2)
        wait = _wait_once_per_task(barrier)
        original_booking_bump = booking_persistence._bump_booking_revisions
        original_facility_bump = facility_persistence._bump_revision

        async def booking_bump(*args, **kwargs):
            await wait()
            return await original_booking_bump(*args, **kwargs)

        async def facility_bump(db, collection_name, *args, **kwargs):
            if collection_name == "courts":
                await wait()
            return await original_facility_bump(db, collection_name, *args, **kwargs)

        monkeypatch.setattr(booking_persistence, "_bump_booking_revisions", booking_bump)
        monkeypatch.setattr(facility_persistence, "_bump_revision", facility_bump)

        async def make_booking():
            return await create_booking(
                database,
                _booking_request(court_id, interval),
                "barrier-booking-user",
                "booking-vs-block-create",
                student={
                    "full_name": "Barrier Student",
                    "email": "barrier.student@example.com",
                },
                settings=_booking_email_settings(),
            )

        async def make_block():
            return await add_admin_block(database, court_id, interval)

        results = await asyncio.gather(
            make_booking(),
            make_block(),
            return_exceptions=True,
        )
        booking = await database["bookings"].find_one({"court_id": court_id})
        active_blocks = await database["admin_blocks"].count_documents(
            {"court_id": court_id, "status": {"$ne": "cancelled"}}
        )
        assert (booking is not None) != (active_blocks == 1)
        assert booking is None or booking["status"] == "confirmed"
        assert active_blocks in {0, 1}
        assert sum(not isinstance(result, BaseException) for result in results) == 1
    finally:
        await client.drop_database(database.name)
        await client.close()


@pytest.mark.asyncio
async def test_concurrent_overlapping_block_creations_commit_only_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _require_local_uri(MONGODB_URI)
    client = AsyncMongoClient(MONGODB_URI, tz_aware=True)
    database = client[f"test_admin_module_{uuid4().hex}"]
    try:
        await _require_local_replica_set(client)
        await initialize_database_indexes(database)
        court_id, _ = await _seed_court(database)
        interval = _future_interval()
        barrier = asyncio.Barrier(2)
        wait = _wait_once_per_task(barrier)
        original_bump = facility_persistence._bump_revision

        async def synchronized_bump(db, collection_name, *args, **kwargs):
            if collection_name == "courts":
                await wait()
            return await original_bump(db, collection_name, *args, **kwargs)

        monkeypatch.setattr(facility_persistence, "_bump_revision", synchronized_bump)
        results = await asyncio.gather(
            add_admin_block(database, court_id, interval),
            add_admin_block(database, court_id, interval),
            return_exceptions=True,
        )
        assert sum(not isinstance(result, BaseException) for result in results) == 1
        assert sum(isinstance(result, FacilityConfigurationConflict) for result in results) == 1
        assert await database["admin_blocks"].count_documents(
            {"court_id": court_id, "status": {"$ne": "cancelled"}}
        ) == 1
    finally:
        await client.drop_database(database.name)
        await client.close()
