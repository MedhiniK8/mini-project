import asyncio
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from bson import ObjectId
from pymongo import AsyncMongoClient
from pymongo.errors import DuplicateKeyError

from app.contracts.booking import BookingRequest
from app.contracts.booking import TimeInterval
from app.contracts.registration import RegistrationRequest
from app.e3_persistence.admin_accounts import AdminEmailConflict, register_admin
from app.e3_persistence.bookings import BookingBlocked, create_booking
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


def _wait_once_per_task(barrier: asyncio.Barrier):
    seen: set[asyncio.Task] = set()

    async def wait() -> None:
        task = asyncio.current_task()
        if task is not None and task not in seen:
            seen.add(task)
            await barrier.wait()

    return wait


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
