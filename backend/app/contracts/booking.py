"""Shared booking and engine data contracts; no booking logic is implemented here."""

from datetime import datetime, timezone
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictContract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TimeInterval(StrictContract):
    """A non-empty, half-open interval with offset-aware endpoints normalized to UTC."""

    start: datetime
    end: datetime

    @model_validator(mode="after")
    def validate_and_normalize(self) -> Self:
        for field_name in ("start", "end"):
            value = getattr(self, field_name)
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{field_name} must include a timezone offset")
            setattr(self, field_name, value.astimezone(timezone.utc))
        if self.start >= self.end:
            raise ValueError("start must be earlier than end")
        return self


def intervals_overlap(left: TimeInterval, right: TimeInterval) -> bool:
    """Return whether two half-open intervals overlap."""
    return left.start < right.end and right.start < left.end


class EquipmentRequest(StrictContract):
    equipment_id: UUID
    quantity: int = Field(strict=True, gt=0)


class BookingRequest(StrictContract):
    court_id: UUID
    interval: TimeInterval
    player_count: int = Field(strict=True, gt=0)
    equipment: list[EquipmentRequest] = Field(default_factory=list)

    @model_validator(mode="after")
    def equipment_ids_must_be_unique(self) -> Self:
        identifiers = [item.equipment_id for item in self.equipment]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Each equipment type can only be requested once.")
        return self


class LockToken(StrictContract):
    token_id: UUID
    resource_id: str = Field(min_length=1)
    interval: TimeInterval


class ValidationResult(StrictContract):
    valid: bool
    errors: list[str] = Field(default_factory=list)


class TransactionResult(StrictContract):
    succeeded: bool
    booking_id: UUID | None = None
    error_code: str | None = None
