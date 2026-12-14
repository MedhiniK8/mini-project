"""Interim environment-token authentication for facility administration routes."""

import secrets

from fastapi import Header, HTTPException, Request, status


async def require_admin_token(
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> None:
    if authorization is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid admin bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    configured_token = request.app.state.settings.admin_api_token
    if configured_token is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Facility administration is unavailable until ADMIN_API_TOKEN is configured.",
        )

    parts = authorization.split()
    if (
        len(parts) != 2
        or parts[0].casefold() != "bearer"
        or not secrets.compare_digest(
            parts[1],
            configured_token.get_secret_value(),
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid admin bearer token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
