"""Environment-backed application settings."""

import math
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
    brevo_api_key: SecretStr | None = None
    brevo_sender_email: str | None = None
    brevo_sender_name: str | None = None
    brevo_timeout_seconds: float = 15.0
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
    def brevo_configured(self) -> bool:
        return bool(
            self.brevo_api_key
            and self.brevo_api_key.get_secret_value().strip()
            and self.brevo_sender_email
            and self.brevo_sender_email.strip()
            and self.brevo_sender_name
            and self.brevo_sender_name.strip()
        )

    @field_validator("brevo_api_key", mode="before")
    @classmethod
    def brevo_api_key_must_be_safe(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, str):
            value = value.strip()
            if any(ord(character) < 33 or ord(character) > 126 for character in value):
                raise ValueError("Brevo API key is invalid")
        return value

    @field_validator("email_payload_encryption_key", mode="before")
    @classmethod
    def empty_email_secret_is_unconfigured(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("brevo_sender_email", "brevo_sender_name", mode="before")
    @classmethod
    def empty_brevo_sender_field_is_unconfigured(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("brevo_sender_name")
    @classmethod
    def brevo_sender_name_must_be_safe(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if len(value) > 100 or any(
            ord(character) < 32 or ord(character) == 127 for character in value
        ):
            raise ValueError("Brevo sender name is invalid")
        return value

    @field_validator("brevo_sender_email")
    @classmethod
    def brevo_sender_email_must_be_valid(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if (
            len(value) > 254
            or value.count("@") != 1
            or any(ord(character) < 33 or ord(character) == 127 for character in value)
        ):
            raise ValueError("Brevo sender email is invalid")
        local, domain = value.split("@")
        label_pattern = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
        if (
            not local
            or len(local) > 64
            or any(
                not part
                or re.fullmatch(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+", part) is None
                for part in local.split(".")
            )
            or len(domain) > 253
            or len(domain.split(".")) < 2
            or any(label_pattern.fullmatch(label) is None for label in domain.split("."))
        ):
            raise ValueError("Brevo sender email is invalid")
        return value

    @field_validator("brevo_timeout_seconds")
    @classmethod
    def brevo_timeout_must_be_positive(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError("Brevo timeout must be positive")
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
