"""Frontend-origin and settings validation tests."""

import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        ("http://localhost:5173", "http://localhost:5173"),
        ("http://127.0.0.1:5173/", "http://127.0.0.1:5173"),
        ("http://localhost:3000", "http://localhost:3000"),
        ("  http://127.0.0.1:8080/  ", "http://127.0.0.1:8080"),
        (
            "https://mini-project-tan-nine.vercel.app",
            "https://mini-project-tan-nine.vercel.app",
        ),
        (
            "https://mini-project-tan-nine.vercel.app:443/",
            "https://mini-project-tan-nine.vercel.app",
        ),
        (
            "https://mini-project-hfwhtpnt1-medhinik8s-projects.vercel.app/",
            "https://mini-project-hfwhtpnt1-medhinik8s-projects.vercel.app",
        ),
        (
            "HTTPS://MINI-PROJECT-HFWHTPNT1-MEDHINIK8S-PROJECTS.VERCEL.APP/",
            "https://mini-project-hfwhtpnt1-medhinik8s-projects.vercel.app",
        ),
    ],
)
def test_frontend_origin_accepts_configured_hosts_and_normalizes(
    origin: str,
    expected: str,
) -> None:
    assert Settings(_env_file=None, frontend_origin=origin).frontend_origin == expected


@pytest.mark.parametrize(
    "origin",
    [
        "http://example.com",
        "https://example.com",
        "https://mini-project-tan-nine.vercel.app:444",
        "https://preview.example.com",
        "https://mini-project.vercel.app.evil.example",
        "https://bad..vercel.app",
        "https://mini-project-preview.vercel.app:444",
        "http://localhost",
        "http://localhost:0",
        "http://localhost:65536",
        "http://localhost:bad",
        "http://localhost:5173/path",
        "http://localhost:5173//",
        "http://user@localhost:5173",
        "http://@localhost:5173",
        "http://user:pass@localhost:5173",
        "http://localhost:5173?",
        "http://localhost:5173#",
        "http://localhost:5173/?query=1",
        "not a url",
        "http://[::1]:5173",
    ],
)
def test_frontend_origin_rejects_unapproved_or_non_origin_urls(origin: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, frontend_origin=origin)


def test_origin_change_preserves_existing_security_and_database_settings() -> None:
    settings = Settings(
        _env_file=None,
        mongodb_uri="mongodb://example.invalid",
        mongodb_database="courtside-test",
        mongodb_connect_timeout_ms=2000,
        frontend_origin="https://mini-project-tan-nine.vercel.app",
        admin_api_token="admin-test-token",
        admin_registration_secret="registration-test-secret",
        session_lifetime_seconds=3600,
        session_cookie_secure=True,
        session_cookie_name="courtside_session",
    )

    assert settings.mongodb_uri == "mongodb://example.invalid"
    assert settings.mongodb_database == "courtside-test"
    assert settings.mongodb_connect_timeout_ms == 2000
    assert isinstance(settings.admin_api_token, SecretStr)
    assert isinstance(settings.admin_registration_secret, SecretStr)
    assert settings.session_lifetime_seconds == 3600
    assert settings.session_cookie_secure is True
    assert settings.session_cookie_is_secure is True
    assert settings.session_cookie_name == "courtside_session"
    assert settings.session_cookie_samesite == "none"


def test_local_session_cookie_policy_remains_strict_and_insecure_for_development() -> None:
    settings = Settings(_env_file=None, frontend_origin="http://localhost:5173")

    assert settings.session_cookie_secure is False
    assert settings.session_cookie_is_secure is False
    assert settings.session_cookie_samesite == "strict"


def test_production_frontend_origin_forces_secure_cross_site_cookie_policy() -> None:
    settings = Settings(
        _env_file=None,
        frontend_origin="https://mini-project-tan-nine.vercel.app",
        session_cookie_secure=False,
    )

    assert settings.session_cookie_is_secure is True
    assert settings.session_cookie_samesite == "none"


def test_vercel_preview_origin_uses_secure_cross_site_cookie_policy() -> None:
    settings = Settings(
        _env_file=None,
        frontend_origin=(
            "https://mini-project-hfwhtpnt1-medhinik8s-projects.vercel.app/"
        ),
    )

    assert settings.frontend_origin == (
        "https://mini-project-hfwhtpnt1-medhinik8s-projects.vercel.app"
    )
    assert settings.session_cookie_is_secure is True
    assert settings.session_cookie_samesite == "none"
