"""Password verification and opaque server-side session persistence."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.e3_persistence.passwords import hash_password, verify_password


class InvalidCredentials(Exception):
    """Raised when an email/password pair does not identify a student."""


async def ensure_auth_indexes(database: AsyncDatabase[dict[str, Any]]) -> None:
    await database["sessions"].create_index(
        [("token_hash", ASCENDING)], unique=True, name="uq_sessions_token_hash"
    )
    await database["sessions"].create_index(
        [("usn", ASCENDING)], name="ix_sessions_usn"
    )
    await database["sessions"].create_index(
        [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_sessions_expiry"
    )


async def authenticate_student(
    database: AsyncDatabase[dict[str, Any]],
    email: str,
    password: str,
) -> dict[str, Any]:
    await ensure_auth_indexes(database)
    user = await database["users"].find_one({"email": email.strip().lower()})
    if user is None:
        raise InvalidCredentials
    if not await verify_password(user["password_hash"], password):
        raise InvalidCredentials
    return user


async def create_session(
    database: AsyncDatabase[dict[str, Any]],
    student_usn: str,
    lifetime_seconds: int,
) -> tuple[str, str, datetime]:
    if lifetime_seconds <= 0:
        raise ValueError("Session lifetime must be positive.")
    await ensure_auth_indexes(database)
    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=lifetime_seconds)
    await database["sessions"].insert_one(
        {
            "session_id": str(uuid4()),
            "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
            "csrf_token": csrf_token,
            "usn": student_usn,
            "expires_at": expires_at,
            "created_at": datetime.now(timezone.utc),
        }
    )
    return token, csrf_token, expires_at


async def get_session(
    database: AsyncDatabase[dict[str, Any]],
    token: str,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    session = await database["sessions"].find_one(
        {
            "token_hash": token_hash,
            "expires_at": {"$gt": datetime.now(timezone.utc)},
        }
    )
    if session is None:
        await database["sessions"].delete_one({"token_hash": token_hash})
        return None
    user = await database["users"].find_one({"usn": session["usn"]})
    if user is None:
        await database["sessions"].delete_one({"token_hash": token_hash})
        return None
    return session, user


async def delete_session(
    database: AsyncDatabase[dict[str, Any]],
    token: str,
) -> None:
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    await database["sessions"].delete_one({"token_hash": token_hash})


async def update_student_profile(
    database: AsyncDatabase[dict[str, Any]],
    student_usn: str,
    full_name: str,
    mobile_number: str,
) -> dict[str, Any] | None:
    await database["users"].update_one(
        {"usn": student_usn},
        {"$set": {"full_name": full_name, "mobile_number": mobile_number}},
    )
    return await database["users"].find_one({"usn": student_usn})


async def change_student_password(
    database: AsyncDatabase[dict[str, Any]],
    student_usn: str,
    current_password: str,
    new_password: str,
    current_session_id: str,
) -> None:
    user = await database["users"].find_one({"usn": student_usn})
    if user is None:
        raise InvalidCredentials
    if not await verify_password(user["password_hash"], current_password):
        raise InvalidCredentials from None
    password_hash = await hash_password(new_password)

    async def transaction_body(session: Any) -> None:
        await database["users"].update_one(
            {"usn": student_usn},
            {"$set": {"password_hash": password_hash}},
            session=session,
        )
        await database["sessions"].delete_many(
            {"usn": student_usn, "session_id": {"$ne": current_session_id}},
            session=session,
        )

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)
