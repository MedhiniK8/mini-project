"""Student-registration request and response contracts."""

import re
from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator


_APPROVED_BRANCHES = frozenset(
    {"BCS", "BCI", "BEC", "BEE", "BME", "BCV", "BAR", "BCA", "BBA", "BARC", "BBT"}
)
_BRANCH_PATTERN = "|".join(sorted(_APPROVED_BRANCHES, key=len, reverse=True))
STUDENT_EMAIL_DOMAIN = "kletech.ac.in"
_USN_PATTERN = re.compile(
    rf"01fe(?P<year>[0-9]{{2}})(?P<branch>{_BRANCH_PATTERN})(?P<serial>[0-9]{{3}})",
    re.IGNORECASE,
)


def validate_full_name_text(value: str) -> str:
    allowed = all(char.isalpha() or char in " -'." for char in value)
    if (
        len(value) < 2
        or len(value) > 100
        or value != value.strip()
        or "  " in value
        or not allowed
        or not any(char.isalpha() for char in value)
    ):
        raise ValueError(
            "Enter a 2–100 character name using letters, spaces, hyphens, apostrophes or periods."
        )
    return value


def validate_mobile_text(value: str) -> str:
    if not re.fullmatch(r"[6-9][0-9]{9}", value):
        raise ValueError("Mobile number must be a valid 10-digit Indian mobile number")
    return value


class RegistrationRequest(BaseModel):
    """Strict public payload for registering a student."""

    model_config = ConfigDict(extra="forbid")

    full_name: str = Field(min_length=2, max_length=100)
    usn: str = Field(min_length=12, max_length=13)
    email: str = Field(min_length=1, max_length=254)
    branch: str = Field(min_length=2, max_length=4)
    mobile_number: str = Field(min_length=10, max_length=10)
    password: SecretStr
    confirm_password: SecretStr
    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        return validate_full_name_text(value)

    @field_validator("usn", mode="before")
    @classmethod
    def normalize_usn(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("branch", mode="before")
    @classmethod
    def normalize_branch(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def require_institutional_email(cls, value: str) -> str:
        if not value.endswith(f"@{STUDENT_EMAIL_DOMAIN}"):
            raise ValueError(f"Student email must use the @{STUDENT_EMAIL_DOMAIN} domain")
        return value

    @field_validator("mobile_number", mode="before")
    @classmethod
    def validate_indian_mobile_number(cls, value: object) -> object:
        if not isinstance(value, str):
            raise ValueError("Mobile number must be a valid 10-digit Indian mobile number")
        return validate_mobile_text(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret) < 8 or not secret.strip():
            raise ValueError("Password must contain at least 8 characters and not be whitespace-only")
        return value

    @model_validator(mode="after")
    def validate_registration_identity(self) -> Self:
        match = _USN_PATTERN.fullmatch(self.usn)
        if match is None or not 1 <= int(match.group("serial")) <= 999:
            raise ValueError("USN must use the 01FE prefix, an approved branch, and serial 001–999")
        current_year = date.today().year
        valid_years = {f"{(current_year - offset) % 100:02d}" for offset in range(4)}
        if match.group("year") not in valid_years:
            raise ValueError("USN admission year must be from the current year through three years earlier")
        if match.group("branch").upper() not in _APPROVED_BRANCHES:
            raise ValueError("USN contains an unapproved branch code")
        if self.branch != match.group("branch").upper():
            raise ValueError("Branch must match the branch encoded in the USN")
        if self.email != f"{self.usn}@{STUDENT_EMAIL_DOMAIN}":
            raise ValueError("Email must be generated from the USN")
        if self.password.get_secret_value() != self.confirm_password.get_secret_value():
            raise ValueError("Password and confirmation must match")
        return self


class RegistrationResponse(BaseModel):
    """Safe response returned after the student record has been stored."""

    status: str
    email: str
