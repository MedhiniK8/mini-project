"""Environment-backed application settings."""

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration for the API and its optional MongoDB connection."""

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    mongodb_uri: str | None = None
    mongodb_database: str = "mini-project"
    mongodb_connect_timeout_ms: int = 5000
    frontend_origin: str = "http://localhost:5173"
    admin_api_token: SecretStr | None = None
    admin_registration_secret: SecretStr | None = None
    session_lifetime_seconds: int = 28800
    session_cookie_secure: bool = False
    session_cookie_name: str = "sports_booking_session"

    @field_validator("session_lifetime_seconds")
    @classmethod
    def session_lifetime_must_be_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Session lifetime must be positive")
        return value

    @field_validator("mongodb_uri", mode="before")
    @classmethod
    def empty_uri_is_unconfigured(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("mongodb_connect_timeout_ms")
    @classmethod
    def timeout_must_be_positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("MongoDB connection timeout must be positive")
        return value

    @field_validator("admin_api_token", mode="before")
    @classmethod
    def empty_admin_token_is_unconfigured(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("admin_registration_secret", mode="before")
    @classmethod
    def empty_admin_registration_secret_is_unconfigured(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("frontend_origin")
    @classmethod
    def frontend_origin_must_be_allowed(cls, value: str) -> str:
        origin = value.strip()
        try:
            parsed = urlsplit(origin)
            port = parsed.port
        except ValueError:
            parsed = None
            port = None

        if parsed is not None:
            local_host = parsed.hostname in {"localhost", "127.0.0.1"}
            is_local_origin = (
                parsed.scheme == "http"
                and local_host
                and port is not None
                and 1 <= port <= 65535
            )
            is_production_origin = (
                parsed.scheme == "https"
                and parsed.hostname == "mini-project-tan-nine.vercel.app"
                and port in {None, 443}
            )
            has_no_credentials = (
                parsed.username is None
                and parsed.password is None
                and "@" not in parsed.netloc
            )
            has_no_query_or_fragment = "?" not in origin and "#" not in origin
            is_origin_only = parsed.path in {"", "/"}
            is_valid_origin = (
                (is_local_origin or is_production_origin)
                and has_no_credentials
                and has_no_query_or_fragment
                and is_origin_only
            )
        else:
            is_valid_origin = False

        if not is_valid_origin:
            raise ValueError(
                "Frontend origin must be a local development origin or the configured production origin"
            )
        return origin.rstrip("/")
