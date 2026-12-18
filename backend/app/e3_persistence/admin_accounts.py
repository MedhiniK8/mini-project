"""Admin account persistence and cross-account email reservation."""

import secrets
from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.e3_persistence.authentication import build_session_record
from app.e3_persistence.passwords import hash_password, verify_password


class AdminCredentialsError(Exception):
    pass


class AdminEmailConflict(Exception):
    pass


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def ensure_admin_indexes(database: AsyncDatabase[dict[str, Any]]) -> None:
    await database["admins"].create_index(
        [("email", ASCENDING)],
        unique=True,
        name="uq_admins_email",
    )
    await database["account_emails"].create_index(
        [("email", ASCENDING)],
        unique=True,
        name="uq_account_emails_email",
    )


async def register_admin(
    database: AsyncDatabase[dict[str, Any]],
    full_name: str,
    email: str,
    mobile_number: str,
    password: str,
) -> dict[str, Any]:
    admin, _ = await _register_admin(
        database, full_name, email, mobile_number, password, None
    )
    return admin


async def register_admin_with_session(
    database: AsyncDatabase[dict[str, Any]],
    full_name: str,
    email: str,
    mobile_number: str,
    password: str,
    session_lifetime_seconds: int,
) -> tuple[dict[str, Any], str, str, datetime]:
    session_record = build_session_record(
        None, session_lifetime_seconds, account_type="admin", user_id=ObjectId()
    )
    account_id = session_record[3]["user_id"]
    admin, persisted_session = await _register_admin(
        database,
        full_name,
        email,
        mobile_number,
        password,
        (session_record, account_id),
    )
    assert persisted_session is not None
    token, csrf_token, expires_at, _ = persisted_session
    return admin, token, csrf_token, expires_at


async def _register_admin(
    database: AsyncDatabase[dict[str, Any]],
    full_name: str,
    email: str,
    mobile_number: str,
    password: str,
    session_context: tuple[tuple[str, str, datetime, dict[str, Any]], ObjectId] | None,
) -> tuple[dict[str, Any], tuple[str, str, datetime, dict[str, Any]] | None]:
    normalized_email = normalize_email(email)
    admin_id = session_context[1] if session_context is not None else ObjectId()
    password_hash = await hash_password(password)

    async def transaction_body(session: Any) -> dict[str, Any]:
        return await register_admin_in_transaction(
            database,
            full_name,
            normalized_email,
            mobile_number,
            password_hash,
            admin_id,
            session,
            session_context[0][3] if session_context is not None else None,
        )

    try:
        async with database.client.start_session() as mongo_session:
            admin = await mongo_session.with_transaction(transaction_body)
            return admin, session_context[0] if session_context is not None else None
    except DuplicateKeyError as error:
        raise AdminEmailConflict from error


async def register_admin_in_transaction(
    database: AsyncDatabase[dict[str, Any]],
    full_name: str,
    email: str,
    mobile_number: str,
    password_hash: str,
    admin_id: ObjectId,
    session: Any,
    session_document: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create an admin and reserve its email in a caller-owned transaction."""
    normalized_email = normalize_email(email)
    existing_reservation = await database["account_emails"].find_one(
        {"email": normalized_email}, session=session
    )
    existing_admin = await database["admins"].find_one(
        {"email": normalized_email}, session=session
    )
    existing_student = await database["users"].find_one(
        {
            "$expr": {
                "$eq": [
                    {
                        "$toLower": {
                            "$trim": {"input": {"$ifNull": ["$email", ""]}}
                        }
                    },
                    normalized_email,
                ]
            }
        },
        session=session,
    )
    if existing_reservation is not None or existing_admin is not None or existing_student is not None:
        raise AdminEmailConflict

    now = datetime.now(timezone.utc)
    admin = {
        "_id": admin_id,
        "full_name": full_name,
        "email": normalized_email,
        "mobile_number": mobile_number,
        "password_hash": password_hash,
        "created_at": now,
        "updated_at": now,
    }
    try:
        await database["admins"].insert_one(admin, session=session)
        await database["account_emails"].insert_one(
            {
                "email": normalized_email,
                "account_type": "admin",
                "account_id": admin_id,
                "created_at": now,
            },
            session=session,
        )
        if session_document is not None:
            await database["sessions"].insert_one(session_document, session=session)
    except DuplicateKeyError as error:
        raise AdminEmailConflict from error
    return admin


async def authenticate_admin(
    database: AsyncDatabase[dict[str, Any]],
    email: str,
    password: str,
) -> dict[str, Any]:
    admin = await database["admins"].find_one({"email": normalize_email(email)})
    if admin is None:
        raise AdminCredentialsError
    if not await verify_password(admin["password_hash"], password):
        raise AdminCredentialsError
    return admin
