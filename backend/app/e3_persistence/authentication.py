"""Password verification and opaque server-side session persistence."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import uuid4
from bson import ObjectId

from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase

from app.e3_persistence.passwords import hash_password, verify_password


class InvalidCredentials(Exception):
    """Raised when an email/password pair is invalid or identifies multiple roles."""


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
    user = await database["users"].find_one({"email": email.strip().lower()})
    if user is None:
        raise InvalidCredentials
    if not await verify_password(user["password_hash"], password):
        raise InvalidCredentials
    return user


async def authenticate_account(
    database: AsyncDatabase[dict[str, Any]],
    email: str,
    password: str,
) -> tuple[Literal["student", "admin"], dict[str, Any]]:
    normalized_email = email.strip().lower()
    email_query = {
        "$expr": {
            "$eq": [
                {
                    "$toLower": {
                        "$trim": {
                            "input": {"$ifNull": ["$email", ""]},
                        }
                    }
                },
                normalized_email,
            ]
        }
    }
    student = await database["users"].find_one(email_query)
    admin = await database["admins"].find_one(email_query)

    if student is not None and admin is not None:
        raise InvalidCredentials
    if student is not None:
        account_type: Literal["student", "admin"] = "student"
        account = student
    elif admin is not None:
        account_type = "admin"
        account = admin
    else:
        raise InvalidCredentials

    password_hash = account.get("password_hash")
    if not isinstance(password_hash, str) or not await verify_password(password_hash, password):
        raise InvalidCredentials
    return account_type, account


async def create_session(
    database: AsyncDatabase[dict[str, Any]],
    student_usn: str | None,
    lifetime_seconds: int,
    account_type: str = "student",
    user_id: ObjectId | str | None = None,
) -> tuple[str, str, datetime]:
    if lifetime_seconds <= 0:
        raise ValueError("Session lifetime must be positive.")
    token, csrf_token, expires_at, document = build_session_record(
        student_usn, lifetime_seconds, account_type, user_id
    )

    async def transaction_body(session: Any) -> None:
        await database["sessions"].insert_one(document, session=session)

    async with database.client.start_session() as session:
        await session.with_transaction(transaction_body)
    return token, csrf_token, expires_at


def build_session_record(
    student_usn: str | None,
    lifetime_seconds: int,
    account_type: str = "student",
    user_id: ObjectId | str | None = None,
) -> tuple[str, str, datetime, dict[str, Any]]:
    """Build a session document for insertion in an existing transaction."""
    if lifetime_seconds <= 0:
        raise ValueError("Session lifetime must be positive.")
    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=lifetime_seconds)
    document: dict[str, Any] = {
        "session_id": str(uuid4()),
        "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
        "csrf_token": csrf_token,
        "account_type": account_type,
        "user_id": user_id,
        "expires_at": expires_at,
        "created_at": datetime.now(timezone.utc),
    }
    if student_usn is not None:
        document["usn"] = student_usn
    return token, csrf_token, expires_at, document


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
    account_type = session.get("account_type", "student")
    if account_type not in {"student", "admin"}:
        await database["sessions"].delete_one({"token_hash": token_hash})
        return None
    if account_type == "admin":
        user_id = session.get("user_id")
        if not isinstance(user_id, ObjectId):
            await database["sessions"].delete_one({"token_hash": token_hash})
            return None
        user = await database["admins"].find_one({"_id": user_id})
    else:
        user_id = session.get("user_id")
        if isinstance(user_id, ObjectId):
            user = await database["users"].find_one({"_id": user_id})
        else:
            usn = session.get("usn")
            user = await database["users"].find_one({"usn": usn}) if usn else None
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
