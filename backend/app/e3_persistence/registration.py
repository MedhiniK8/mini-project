"""MongoDB persistence operations for student registration."""

from datetime import datetime, timezone
from typing import Any
from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.contracts.registration import RegistrationRequest, STUDENT_EMAIL_DOMAIN
from app.e3_persistence.passwords import hash_password
from pymongo.errors import DuplicateKeyError


def generated_student_email(usn: str) -> str:
    """Derive the only valid student email from the USN."""
    return f"{usn.strip().lower()}@{STUDENT_EMAIL_DOMAIN}"


async def create_student(
    database: AsyncDatabase[dict[str, Any]],
    registration: RegistrationRequest,
) -> str:
    """Reserve an email atomically and store a validated Argon2id-hashed user record."""
    expected_email = generated_student_email(registration.usn)
    if registration.email != expected_email:
        raise ValueError("Email must be generated from the USN")
    password_hash = await hash_password(registration.password.get_secret_value())

    async def transaction_body(session: Any) -> None:
        await create_student_with_password_hash_in_transaction(
            database, registration, password_hash, session
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)
    return expected_email


async def create_student_with_password_hash_in_transaction(
    database: AsyncDatabase[dict[str, Any]],
    registration: RegistrationRequest,
    password_hash: str,
    session: Any,
) -> dict[str, Any]:
    """Create a student and reserve its email within a caller-owned transaction."""
    expected_email = generated_student_email(registration.usn)
    if registration.email != expected_email:
        raise ValueError("Email must be generated from the USN")
    pending = {
        "full_name": registration.full_name,
        "usn": registration.usn,
        "email": expected_email,
        "branch": registration.branch,
        "mobile_number": registration.mobile_number,
        "password_hash": password_hash,
    }
    return await create_student_from_pending_in_transaction(database, pending, session)


async def create_student_from_pending_in_transaction(
    database: AsyncDatabase[dict[str, Any]],
    pending: dict[str, Any],
    session: Any,
) -> dict[str, Any]:
    """Create a student from a validated, password-hash-only pending registration."""
    expected_email = generated_student_email(pending["usn"])
    if pending.get("email") != expected_email:
        raise ValueError("Email must be generated from the USN")
    existing_usn = await database["users"].find_one(
        {"usn": pending["usn"]}, session=session
    )
    existing_admin = await database["admins"].find_one(
        {"email": expected_email}, session=session
    )
    reservation = await database["account_emails"].find_one(
        {"email": expected_email}, session=session
    )
    if existing_usn is not None or existing_admin is not None or reservation is not None:
        raise DuplicateKeyError("Duplicate student identity or account email")

    user = {
        "_id": ObjectId(),
        "full_name": pending["full_name"],
        "usn": pending["usn"],
        "email": expected_email,
        "branch": pending["branch"],
        "mobile_number": pending["mobile_number"],
        "password_hash": pending["password_hash"],
        "created_at": datetime.now(timezone.utc),
    }
    await database["users"].insert_one(user, session=session)
    await database["account_emails"].insert_one(
        {
            "email": expected_email,
            "account_type": "student",
            "account_id": user["_id"],
            "created_at": datetime.now(timezone.utc),
        },
        session=session,
    )
    return user
