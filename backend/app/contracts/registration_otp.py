"""Request and response contracts for registration OTP verification."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegistrationOtpRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_id: str = Field(min_length=24, max_length=24)
    otp: str = Field(min_length=6, max_length=6)

    @field_validator("challenge_id")
    @classmethod
    def challenge_id_must_be_object_id(cls, value: str) -> str:
        if re.fullmatch(r"[0-9a-fA-F]{24}", value) is None:
            raise ValueError("Registration challenge is invalid or expired.")
        return value

    @field_validator("otp")
    @classmethod
    def otp_must_be_six_digits(cls, value: str) -> str:
        if re.fullmatch(r"[0-9]{6}", value) is None:
            raise ValueError("Enter the six-digit verification code.")
        return value


class RegistrationResendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge_id: str = Field(min_length=24, max_length=24)

    @field_validator("challenge_id")
    @classmethod
    def challenge_id_must_be_object_id(cls, value: str) -> str:
        if re.fullmatch(r"[0-9a-fA-F]{24}", value) is None:
            raise ValueError("Registration challenge is invalid or expired.")
        return value


class RegistrationChallengeResponse(BaseModel):
    status: str
    challenge_id: str
    expires_in_seconds: int = 300
    resend_after_seconds: int = 60


class RegistrationResendResponse(BaseModel):
    status: str = "accepted"
    expires_in_seconds: int = 300
    resend_after_seconds: int = 60
