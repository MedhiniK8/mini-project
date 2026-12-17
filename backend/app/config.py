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
    def frontend_origin_must_be_local(cls, value: str) -> str:
        try:
            parsed = urlsplit(value)
            is_local_origin = (
                parsed.scheme == "http"
                and parsed.hostname in {"localhost", "127.0.0.1"}
                and parsed.port is not None
                and parsed.path in {"", "/"}
                and not parsed.username
                and not parsed.password
                and not parsed.query
                and not parsed.fragment
            )
        except ValueError:
            is_local_origin = False
        if not is_local_origin:
            raise ValueError("Frontend origin must be a configured local development origin")
        return value.rstrip("/")
