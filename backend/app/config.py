"""Environment-backed application settings."""

from pathlib import Path
import re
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
    smtp_email: SecretStr | None = None
    smtp_app_password: SecretStr | None = None
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_timeout_seconds: float = 15.0
    email_payload_encryption_key: SecretStr | None = None
    email_payload_encryption_key_id: str = "primary"

    @property
    def session_cookie_is_secure(self) -> bool:
        """Never issue an insecure cookie to an HTTPS frontend deployment."""
        return self.session_cookie_secure or self.frontend_origin.startswith("https://")

    @property
    def session_cookie_samesite(self) -> str:
        """Allow cross-site Vercel-to-Render cookies only with Secure enabled."""
        return "none" if self.session_cookie_is_secure else "strict"

    @property
    def smtp_configured(self) -> bool:
        return bool(
            self.smtp_email
            and self.smtp_email.get_secret_value().strip()
            and self.smtp_app_password
            and self.smtp_app_password.get_secret_value().strip()
        )

    @field_validator(
        "smtp_email", "smtp_app_password", "email_payload_encryption_key", mode="before"
    )
    @classmethod
    def empty_email_secret_is_unconfigured(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("smtp_port")
    @classmethod
    def smtp_port_must_be_valid(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("SMTP port must be between 1 and 65535")
        return value

    @field_validator("smtp_timeout_seconds")
    @classmethod
    def smtp_timeout_must_be_positive(cls, value: float) -> float:
        if value <= 0:
            raise ValueError("SMTP timeout must be positive")
        return value

    @field_validator("smtp_server")
    @classmethod
    def smtp_server_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("SMTP server must not be blank")
        return value

    @field_validator("email_payload_encryption_key_id")
    @classmethod
    def email_payload_key_id_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Email payload encryption key ID must not be blank")
        return value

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
            vercel_host = parsed.hostname is not None and parsed.hostname.endswith(
                ".vercel.app"
            )
            valid_vercel_labels = vercel_host and all(
                re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                for label in parsed.hostname.split(".")
            )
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
            is_vercel_preview_origin = (
                parsed.scheme == "https"
                and valid_vercel_labels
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
                (is_local_origin or is_production_origin or is_vercel_preview_origin)
                and has_no_credentials
                and has_no_query_or_fragment
                and is_origin_only
            )
        else:
            is_valid_origin = False

        if not is_valid_origin:
            raise ValueError(
                "Frontend origin must be local, the configured production origin, or an explicit HTTPS Vercel origin"
            )
        # Canonicalize to the serialized browser Origin: lowercase host/scheme,
        # omit a default port, and remove a permitted trailing slash.
        normalized = f"{parsed.scheme.lower()}://{parsed.hostname.lower()}"
        default_port = 443 if parsed.scheme == "https" else 80
        if port is not None and port != default_port:
            normalized += f":{port}"
        return normalized
