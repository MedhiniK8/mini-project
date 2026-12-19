"""Authenticated announcement listing and per-account read tracking."""

import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings
from app.e3_persistence.announcements import (
    effective_announcement_title,
    effective_announcement_published_at,
    list_event_visible_announcements_for_account,
    list_recent_announcements_for_account,
    mark_all_recent_announcements_read,
    mark_announcement_read,
)
from app.e3_persistence.authentication import get_session
from app.e3_persistence.mongo import get_database

router = APIRouter(prefix="/api/announcements", tags=["announcements"])


async def require_announcement_account(
    request: Request,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
) -> tuple[dict[str, Any], str, str]:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(status_code=401, detail="Please log in to continue.")
    try:
        result = await get_session(database, token)
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Authentication storage is temporarily unavailable.") from error
    if result is None:
        raise HTTPException(status_code=401, detail="Your session has expired. Please log in again.")
    session, account = result
    account_type = session.get("account_type", "student")
    if account_type not in {"student", "admin"} or not account.get("_id"):
        raise HTTPException(status_code=401, detail="Please log in to continue.")
    if account_type == "admin" and account.get("deleted", False):
        raise HTTPException(status_code=403, detail="This administrator account is unavailable.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        csrf = request.headers.get("x-csrf-token")
        if origin != settings.frontend_origin or not csrf or not secrets.compare_digest(
            csrf, session["csrf_token"]
        ):
            raise HTTPException(status_code=403, detail="The request could not be verified.")
    return account, account_type, str(account["_id"])


def _announcement_view(document: dict[str, Any]) -> dict[str, Any]:
    published_at = effective_announcement_published_at(document)
    return {
        "announcement_id": document["announcement_id"],
        "title": effective_announcement_title(document),
        "content": document["content"],
        "start_at": document["start_at"].isoformat(),
        "end_at": document["end_at"].isoformat(),
        "published_at": published_at.isoformat(),
        "is_read": bool(document["is_read"]),
    }


@router.get("")
async def recent_announcements(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    identity: tuple[dict[str, Any], str, str] = Depends(require_announcement_account),
) -> list[dict[str, Any]]:
    _account, account_type, account_id = identity
    try:
        documents = await list_event_visible_announcements_for_account(
            database, account_type=account_type, account_id=account_id
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Announcements are temporarily unavailable.") from error
    return [_announcement_view(item) for item in documents]


@router.get("/unread")
async def unread_announcements(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    identity: tuple[dict[str, Any], str, str] = Depends(require_announcement_account),
) -> list[dict[str, Any]]:
    _account, account_type, account_id = identity
    try:
        documents = await list_recent_announcements_for_account(
            database, account_type=account_type, account_id=account_id, unread_only=True
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Announcements are temporarily unavailable.") from error
    return [_announcement_view(item) for item in documents]


@router.post("/{announcement_id}/read")
async def read_announcement(
    announcement_id: str,
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    identity: tuple[dict[str, Any], str, str] = Depends(require_announcement_account),
) -> dict[str, Any]:
    _account, account_type, account_id = identity
    try:
        marked = await mark_announcement_read(
            database,
            announcement_id=announcement_id,
            account_type=account_type,
            account_id=account_id,
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Announcement read status could not be saved.") from error
    if not marked:
        raise HTTPException(status_code=404, detail="Announcement not found.")
    return {"announcement_id": announcement_id, "is_read": True}


@router.post("/read-all")
async def read_all_announcements(
    database: AsyncDatabase[dict[str, Any]] = Depends(get_database),
    identity: tuple[dict[str, Any], str, str] = Depends(require_announcement_account),
) -> dict[str, int]:
    _account, account_type, account_id = identity
    try:
        marked = await mark_all_recent_announcements_read(
            database, account_type=account_type, account_id=account_id
        )
    except PyMongoError as error:
        raise HTTPException(status_code=503, detail="Announcement read status could not be saved.") from error
    return {"marked_read": marked}
