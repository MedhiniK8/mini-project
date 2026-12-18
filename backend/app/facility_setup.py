"""Validated, non-destructive development facility configuration."""

import argparse
import asyncio
from datetime import time
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.config import Settings
from app.e3_persistence.catalog import (
    SPORTS,
    ensure_catalog_indexes,
    seed_required_sports,
    sport_id_for,
)
from app.e3_persistence.facility import (
    add_court_with_operating_hours,
    add_equipment,
    replace_court_operating_hours,
    set_court_active,
    set_court_capacity,
    set_court_timezone,
    set_equipment_active,
    set_equipment_stock,
    set_sport_player_limits,
)


_SPORT_NAMES = {name.casefold(): name for name, _ in SPORTS}


class StrictConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SportLimitConfig(StrictConfig):
    sport: str
    min_players: int = Field(strict=True, gt=0)
    max_players: int = Field(strict=True, gt=0)

    @field_validator("sport")
    @classmethod
    def normalize_sport(cls, value: str) -> str:
        normalized = _SPORT_NAMES.get(value.strip().casefold())
        if normalized is None:
            raise ValueError("Sport must be one of the six supported sports.")
        return normalized

    @model_validator(mode="after")
    def maximum_must_cover_minimum(self) -> "SportLimitConfig":
        if self.max_players < self.min_players:
            raise ValueError("max_players must be greater than or equal to min_players.")
        return self


class OperatingHoursConfig(StrictConfig):
    weekday: int = Field(strict=True, ge=0, le=6)
    opens_at: time
    closes_at: time

    @model_validator(mode="after")
    def validate_same_day_hours(self) -> "OperatingHoursConfig":
        if (
            self.opens_at.tzinfo is not None
            or self.closes_at.tzinfo is not None
            or self.opens_at.second
            or self.opens_at.microsecond
            or self.closes_at.second
            or self.closes_at.microsecond
            or self.opens_at >= self.closes_at
        ):
            raise ValueError("Hours must be local HH:MM times with opening before closing.")
        return self


class CourtConfig(StrictConfig):
    court_id: UUID
    sport: str
    court_number: str | int
    capacity: int | None = Field(default=None, strict=True, gt=0)
    timezone: str = Field(min_length=1)
    active: bool | None = None
    operating_hours: list[OperatingHoursConfig] = Field(min_length=1)

    @field_validator("sport")
    @classmethod
    def normalize_sport(cls, value: str) -> str:
        normalized = _SPORT_NAMES.get(value.strip().casefold())
        if normalized is None:
            raise ValueError("Sport must be one of the six supported sports.")
        return normalized

    @field_validator("court_number", mode="before")
    @classmethod
    def validate_court_number(cls, value: object) -> object:
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError("court_number must be a non-empty string or integer.")
        if isinstance(value, str) and not value.strip():
            raise ValueError("court_number must be a non-empty string or integer.")
        return value.strip() if isinstance(value, str) else value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("timezone must be a valid IANA timezone name.") from error
        return value

    @model_validator(mode="after")
    def weekdays_must_be_unique(self) -> "CourtConfig":
        weekdays = [item.weekday for item in self.operating_hours]
        if len(weekdays) != len(set(weekdays)):
            raise ValueError("Operating hours may contain each weekday only once.")
        return self


class EquipmentConfig(StrictConfig):
    equipment_id: UUID
    sport: str
    name: str = Field(min_length=1, max_length=100)
    stock: int = Field(strict=True, ge=0)
    active: bool = True

    @field_validator("sport")
    @classmethod
    def normalize_sport(cls, value: str) -> str:
        normalized = _SPORT_NAMES.get(value.strip().casefold())
        if normalized is None:
            raise ValueError("Sport must be one of the six supported sports.")
        return normalized

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Equipment name cannot be blank.")
        return value


class FacilityConfig(StrictConfig):
    sport_limits: list[SportLimitConfig] = Field(default_factory=list)
    courts: list[CourtConfig] = Field(default_factory=list)
    equipment: list[EquipmentConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def reject_duplicate_configuration_ids(self) -> "FacilityConfig":
        sport_names = [item.sport for item in self.sport_limits]
        court_ids = [item.court_id for item in self.courts]
        equipment_ids = [item.equipment_id for item in self.equipment]
        equipment_names = [(item.sport, item.name.casefold()) for item in self.equipment]
        court_numbers = [(item.sport, str(item.court_number)) for item in self.courts]
        if len(sport_names) != len(set(sport_names)):
            raise ValueError("Each sport may have player limits configured only once.")
        if len(court_ids) != len(set(court_ids)):
            raise ValueError("Court IDs must be unique.")
        if len(equipment_ids) != len(set(equipment_ids)):
            raise ValueError("Equipment IDs must be unique.")
        if len(equipment_names) != len(set(equipment_names)):
            raise ValueError("Equipment names must be unique within each sport.")
        if len(court_numbers) != len(set(court_numbers)):
            raise ValueError("Court numbers must be unique within each sport.")
        return self


async def apply_facility_config(
    database: AsyncDatabase[dict[str, Any]],
    config: FacilityConfig,
) -> None:
    """Seed required sports and upsert only explicitly supplied facility values."""
    await ensure_catalog_indexes(database)
    await seed_required_sports(database)

    for item in config.sport_limits:
        await set_sport_player_limits(
            database,
            sport_id_for(item.sport),
            item.min_players,
            item.max_players,
        )

    for item in config.courts:
        court_id = str(item.court_id)
        sport_id = sport_id_for(item.sport)
        existing = await database["courts"].find_one({"court_id": court_id})
        if existing is None:
            if item.capacity is None:
                raise ValueError("New courts require an explicit approved capacity.")
            await add_court_with_operating_hours(
                database,
                court_id,
                sport_id,
                item.court_number,
                str(item.court_number),
                item.capacity,
                item.timezone,
                [
                    {
                        "weekday": hours.weekday,
                        "opens_at": hours.opens_at.strftime("%H:%M"),
                        "closes_at": hours.closes_at.strftime("%H:%M"),
                    }
                    for hours in item.operating_hours
                ],
                item.active is not False,
            )
            continue
        elif (
            existing.get("sport_id") != sport_id
            or existing.get("court_number") != item.court_number
        ):
            raise ValueError("Existing court identity cannot be changed by this setup tool.")
        elif item.capacity is not None:
            await set_court_capacity(database, court_id, item.capacity)
        await set_court_timezone(database, court_id, item.timezone)
        await replace_court_operating_hours(
            database,
            court_id,
            [
                {
                    "weekday": hours.weekday,
                    "opens_at": hours.opens_at.strftime("%H:%M"),
                    "closes_at": hours.closes_at.strftime("%H:%M"),
                }
                for hours in item.operating_hours
            ],
        )
        if item.active is not None:
            await set_court_active(database, court_id, item.active)

    for item in config.equipment:
        equipment_id = str(item.equipment_id)
        sport_id = sport_id_for(item.sport)
        existing = await database["equipment_items"].find_one(
            {"equipment_id": equipment_id}
        )
        if existing is None:
            await add_equipment(
                database,
                equipment_id,
                sport_id,
                item.name,
                item.stock,
                item.active,
            )
        elif (
            existing.get("sport_id") != sport_id
            or existing.get("name") != item.name
        ):
            raise ValueError("Existing equipment identity cannot be changed by this setup tool.")
        await set_equipment_stock(database, equipment_id, item.stock)
        await set_equipment_active(database, equipment_id, item.active)


def _read_config(path: Path) -> FacilityConfig:
    return FacilityConfig.model_validate_json(path.read_text(encoding="utf-8"))


async def _apply(config: FacilityConfig, settings: Settings) -> None:
    if not settings.mongodb_uri:
        raise RuntimeError("MONGODB_URI is not configured.")
    client = AsyncMongoClient(
        settings.mongodb_uri,
        serverSelectionTimeoutMS=settings.mongodb_connect_timeout_ms,
        tz_aware=True,
    )
    try:
        await client.admin.command("ping")
        await apply_facility_config(client[settings.mongodb_database], config)
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate or safely upsert explicit facility configuration."
    )
    parser.add_argument("config_file", type=Path)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Connect to MongoDB and apply the configuration (otherwise validate only).",
    )
    parser.add_argument(
        "--confirm-database",
        help="Must exactly match MONGODB_DATABASE when --apply is used.",
    )
    arguments = parser.parse_args()
    config = _read_config(arguments.config_file)
    settings = Settings()

    if not arguments.apply:
        print(
            "Configuration is valid; no database writes were made. "
            f"Sports limits: {len(config.sport_limits)}, courts: {len(config.courts)}, "
            f"equipment items: {len(config.equipment)}."
        )
        return

    if arguments.confirm_database != settings.mongodb_database:
        raise SystemExit(
            "--confirm-database must exactly match the configured database name."
        )
    asyncio.run(_apply(config, settings))
    print(
        f"Configuration applied to database {settings.mongodb_database!r}; "
        "existing records not listed in the file were preserved."
    )


if __name__ == "__main__":
    main()
