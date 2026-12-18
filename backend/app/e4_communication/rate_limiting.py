"""Rate limiting helpers for authentication routes."""

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, Request, status
from pymongo.asynchronous.database import AsyncDatabase


async def check_rate_limit(
    database: AsyncDatabase[dict[str, Any]],
    request: Request,
    scope: str,
    subject: str,
    limit: int,
) -> None:
    now = datetime.now(timezone.utc)
    window_start = now.replace(second=0, microsecond=0)
    key = f"{scope}:{subject.strip().lower()}:{window_start.isoformat()}"
    result = await database["rate_limits"].find_one_and_update(
        {"_id": key},
        {
            "$setOnInsert": {"expires_at": window_start + timedelta(minutes=2)},
            "$inc": {"count": 1},
        },
        upsert=True,
        return_document=True,
    )
    if result is not None and result.get("count", 0) > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts. Please try again later.",
            headers={"Retry-After": "60"},
        )
