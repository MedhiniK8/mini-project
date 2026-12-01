"""MongoDB persistence operations for student registration."""

import asyncio
from datetime import datetime, timezone
from typing import Any

from argon2 import PasswordHasher, Type
from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.contracts.registration import RegistrationRequest


_PASSWORD_HASHER = PasswordHasher(
    type=Type.ID,
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
)


def generated_student_email(usn: str) -> str:
    """Derive the only valid student email from the USN."""
    return f"{usn.lower()}@gmail.com"


async def create_student(
    database: AsyncDatabase[dict[str, Any]],
    registration: RegistrationRequest,
) -> str:
    """Create unique indexes and store a validated, Argon2id-hashed user record."""
    expected_email = generated_student_email(registration.usn)
    if registration.email != expected_email:
        raise ValueError("Email must be generated from the USN")

    users = database["users"]
    await users.create_index(
        [("email", ASCENDING)],
        unique=True,
        name="uq_users_email",
    )
    await users.create_index(
        [("usn", ASCENDING)],
        unique=True,
        name="uq_users_usn",
    )

    password_hash = await asyncio.to_thread(
        _PASSWORD_HASHER.hash,
        registration.password.get_secret_value(),
    )
    await users.insert_one(
        {
            "full_name": registration.full_name,
            "usn": registration.usn,
            "email": expected_email,
            "branch": registration.branch,
            "mobile_number": registration.mobile_number,
            "password_hash": password_hash,
            "created_at": datetime.now(timezone.utc),
        }
    )
    return expected_email
