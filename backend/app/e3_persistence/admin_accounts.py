"""Admin account persistence and cross-account email reservation."""

import secrets
from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from pymongo import ASCENDING
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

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
    normalized_email = normalize_email(email)
    admin_id = ObjectId()
    now = datetime.now(timezone.utc)
    password_hash = await hash_password(password)

    async def transaction_body(session: Any) -> dict[str, Any]:
        existing_reservation = await database["account_emails"].find_one(
            {"email": normalized_email},
            session=session,
        )
        if existing_reservation is not None:
            raise AdminEmailConflict

        existing_admin = await database["admins"].find_one(
            {"email": normalized_email},
            session=session,
        )
        if existing_admin is not None:
            raise AdminEmailConflict
        existing_student = await database["users"].find_one(
            {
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
            },
            session=session,
        )
        if existing_student is not None:
            raise AdminEmailConflict

        admin = {
            "_id": admin_id,
            "full_name": full_name,
            "email": normalized_email,
            "mobile_number": mobile_number,
            "password_hash": password_hash,
            "created_at": now,
            "updated_at": now,
        }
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
        return admin

    try:
        async with database.client.start_session() as mongo_session:
            return await mongo_session.with_transaction(transaction_body)
    except DuplicateKeyError as error:
        raise AdminEmailConflict from error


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
