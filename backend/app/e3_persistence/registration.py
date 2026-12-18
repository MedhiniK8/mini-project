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

    users = database["users"]

    password_hash = await hash_password(registration.password.get_secret_value())

    async def transaction_body(session: Any) -> None:
        existing_admin = await database["admins"].find_one(
            {"email": expected_email},
            session=session,
        )
        if existing_admin is not None:
            raise DuplicateKeyError("Duplicate account email")
        reservation = await database["account_emails"].find_one(
            {"email": expected_email},
            session=session,
        )
        if reservation is not None:
            raise DuplicateKeyError("Duplicate email reservation")
        user_id = ObjectId()
        await users.insert_one(
            {
                "_id": user_id,
                "full_name": registration.full_name,
                "usn": registration.usn,
                "email": expected_email,
                "branch": registration.branch,
                "mobile_number": registration.mobile_number,
                "password_hash": password_hash,
                "created_at": datetime.now(timezone.utc),
            },
            session=session,
        )
        await database["account_emails"].insert_one(
            {
                "email": expected_email,
                "account_type": "student",
                "account_id": user_id,
                "created_at": datetime.now(timezone.utc),
            },
            session=session,
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)
    return expected_email
