"""Central MongoDB index creation and verification for application readiness."""

from dataclasses import dataclass
from typing import Any

from pymongo import ASCENDING
from pymongo.errors import PyMongoError
from pymongo.asynchronous.database import AsyncDatabase


class IndexReadinessError(RuntimeError):
    """Raised when a required MongoDB index cannot be verified."""


@dataclass(frozen=True)
class IndexSpec:
    collection: str
    name: str
    keys: tuple[tuple[str, int], ...]
    unique: bool = False
    sparse: bool = False
    expire_after_seconds: int | None = None
    partial_filter: dict[str, Any] | None = None
    collation: dict[str, Any] | None = None
    hidden: bool = False

    def create_options(self) -> dict[str, Any]:
        options: dict[str, Any] = {"name": self.name}
        if self.unique:
            options["unique"] = True
        if self.sparse:
            options["sparse"] = True
        if self.expire_after_seconds is not None:
            options["expireAfterSeconds"] = self.expire_after_seconds
        if self.partial_filter is not None:
            options["partialFilterExpression"] = self.partial_filter
        if self.collation is not None:
            options["collation"] = self.collation
        if self.hidden:
            options["hidden"] = True
        return options


REQUIRED_INDEXES = (
    IndexSpec("users", "uq_users_email", (("email", ASCENDING),), unique=True),
    IndexSpec("users", "uq_users_usn", (("usn", ASCENDING),), unique=True),
    IndexSpec("admins", "uq_admins_email", (("email", ASCENDING),), unique=True),
    IndexSpec(
        "account_emails",
        "uq_account_emails_email",
        (("email", ASCENDING),),
        unique=True,
    ),
    IndexSpec("sessions", "uq_sessions_token_hash", (("token_hash", ASCENDING),), unique=True),
    IndexSpec("sessions", "ix_sessions_usn", (("usn", ASCENDING),)),
    IndexSpec(
        "sessions",
        "ix_sessions_user_id_account_type",
        (("user_id", ASCENDING), ("account_type", ASCENDING)),
    ),
    IndexSpec("sessions", "ttl_sessions_expiry", (("expires_at", ASCENDING),), expire_after_seconds=0),
    IndexSpec("announcements", "uq_announcements_id", (("announcement_id", ASCENDING),), unique=True),
    IndexSpec(
        "announcements",
        "ix_announcements_active_period",
        (("start_at", ASCENDING), ("end_at", ASCENDING)),
    ),
    IndexSpec(
        "announcements",
        "ix_announcements_creator",
        (("created_by_user_id", ASCENDING),),
    ),
    IndexSpec(
        "announcements",
        "ix_announcements_published_at",
        (("published_at", ASCENDING),),
    ),
    IndexSpec(
        "announcements",
        "ix_announcements_email_publication_pending",
        (("status", ASCENDING), ("email_notifications_pending", ASCENDING), ("published_at", ASCENDING)),
    ),
    IndexSpec(
        "announcements",
        "ttl_announcements_expiry",
        (("expires_at", ASCENDING),),
        expire_after_seconds=0,
    ),
    IndexSpec(
        "announcement_reads",
        "uq_announcement_reads_account_announcement",
        (("announcement_id", ASCENDING), ("account_type", ASCENDING), ("account_id", ASCENDING)),
        unique=True,
    ),
    IndexSpec(
        "announcement_reads",
        "ix_announcement_reads_account",
        (("account_type", ASCENDING), ("account_id", ASCENDING)),
    ),
    IndexSpec(
        "announcement_reads",
        "ttl_announcement_reads_expiry",
        (("expires_at", ASCENDING),),
        expire_after_seconds=0,
    ),
    IndexSpec("sports", "uq_sports_id", (("sport_id", ASCENDING),), unique=True),
    IndexSpec("courts", "uq_courts_id", (("court_id", ASCENDING),), unique=True),
    IndexSpec(
        "courts",
        "uq_courts_sport_number",
        (("sport_id", ASCENDING), ("court_number", ASCENDING)),
        unique=True,
    ),
    IndexSpec(
        "court_operating_hours",
        "uq_court_hours_weekday",
        (("court_id", ASCENDING), ("weekday", ASCENDING)),
        unique=True,
    ),
    IndexSpec("equipment_items", "uq_equipment_id", (("equipment_id", ASCENDING),), unique=True),
    IndexSpec(
        "equipment_items",
        "uq_equipment_sport_name",
        (("sport_id", ASCENDING), ("name", ASCENDING)),
        unique=True,
        partial_filter={"sport_id": {"$type": "string"}},
    ),
    IndexSpec(
        "admin_blocks",
        "uq_admin_blocks_id",
        (("block_id", ASCENDING),),
        unique=True,
    ),
    IndexSpec(
        "admin_blocks",
        "ix_admin_blocks_court_interval",
        (("court_id", ASCENDING), ("start", ASCENDING), ("end", ASCENDING)),
    ),
    IndexSpec("bookings", "uq_bookings_id", (("booking_id", ASCENDING),), unique=True),
    IndexSpec(
        "bookings",
        "uq_bookings_user_idempotency",
        (("user_id", ASCENDING), ("idempotency_key", ASCENDING)),
        unique=True,
    ),
    IndexSpec(
        "bookings",
        "ix_bookings_court_start",
        (("court_id", ASCENDING), ("status", ASCENDING), ("start", ASCENDING)),
    ),
    IndexSpec("bookings", "ix_bookings_user_start", (("user_id", ASCENDING), ("start", ASCENDING))),
    IndexSpec(
        "slot_claims",
        "uq_slot_claim_court_minute",
        (("court_id", ASCENDING), ("slot_date", ASCENDING), ("minute_index", ASCENDING)),
        unique=True,
    ),
    IndexSpec("slot_claims", "ix_slot_claim_booking", (("booking_id", ASCENDING),)),
    IndexSpec(
        "equipment_allocations",
        "uq_equipment_unit_minute",
        (
            ("equipment_id", ASCENDING),
            ("slot_date", ASCENDING),
            ("minute_index", ASCENDING),
            ("unit_index", ASCENDING),
        ),
        unique=True,
    ),
    IndexSpec(
        "equipment_allocations",
        "ix_equipment_alloc_booking",
        (("booking_id", ASCENDING),),
    ),
    IndexSpec(
        "rate_limits",
        "ttl_rate_limits_expiry",
        (("expires_at", ASCENDING),),
        expire_after_seconds=0,
    ),
    IndexSpec(
        "calendar_outbox",
        "uq_calendar_outbox_event_id",
        (("event_id", ASCENDING),),
        unique=True,
    ),
    IndexSpec(
        "calendar_outbox",
        "ix_calendar_outbox_status_available",
        (("status", ASCENDING), ("available_at", ASCENDING), ("created_at", ASCENDING)),
    ),
    IndexSpec(
        "calendar_outbox",
        "ix_calendar_outbox_status_lease",
        (("status", ASCENDING), ("lease_until", ASCENDING)),
    ),
    IndexSpec(
        "email_outbox",
        "uq_email_outbox_event_key",
        (("event_key", ASCENDING),),
        unique=True,
    ),
    IndexSpec(
        "email_outbox",
        "ix_email_outbox_status_available",
        (("status", ASCENDING), ("available_at", ASCENDING), ("created_at", ASCENDING)),
    ),
    IndexSpec(
        "email_outbox",
        "ix_email_outbox_status_lease",
        (("status", ASCENDING), ("lease_until", ASCENDING)),
    ),
    IndexSpec(
        "announcement_email_campaigns",
        "uq_announcement_email_campaign_id",
        (("announcement_id", ASCENDING),),
        unique=True,
    ),
    IndexSpec(
        "announcement_email_campaigns",
        "ix_announcement_email_campaign_claim",
        (("status", ASCENDING), ("available_at", ASCENDING), ("lease_until", ASCENDING)),
    ),
    IndexSpec(
        "registration_challenges",
        "uq_registration_challenges_email",
        (("email", ASCENDING),),
        unique=True,
    ),
    IndexSpec(
        "registration_challenges",
        "ttl_registration_challenges_expiry",
        (("expires_at", ASCENDING),),
        expire_after_seconds=0,
    ),
)


def _matches_definition(index: dict[str, Any], spec: IndexSpec) -> bool:
    actual_keys = tuple((name, direction) for name, direction in index.get("key", {}).items())
    return (
        actual_keys == spec.keys
        and index.get("unique", False) is spec.unique
        and index.get("sparse", False) is spec.sparse
        and index.get("expireAfterSeconds") == spec.expire_after_seconds
        and index.get("partialFilterExpression") == spec.partial_filter
        and index.get("collation") == spec.collation
        and index.get("hidden", False) is spec.hidden
    )


async def initialize_database_indexes(
    database: AsyncDatabase[dict[str, Any]],
) -> None:
    """Create missing indexes and verify every required definition without dropping any."""
    collection_names = {spec.collection for spec in REQUIRED_INDEXES}
    for spec in REQUIRED_INDEXES:
        try:
            await database[spec.collection].create_index(list(spec.keys), **spec.create_options())
        except PyMongoError as error:
            raise IndexReadinessError(
                f"Required index '{spec.name}' could not be created or verified."
            ) from error

    for collection_name in collection_names:
        try:
            indexes_cursor = await database[collection_name].list_indexes()
            actual_indexes = [index async for index in indexes_cursor]
        except PyMongoError as error:
            raise IndexReadinessError(
                f"Indexes for collection '{collection_name}' could not be inspected."
            ) from error
        for spec in (item for item in REQUIRED_INDEXES if item.collection == collection_name):
            named_index = next(
                (index for index in actual_indexes if index.get("name") == spec.name),
                None,
            )
            if named_index is None or not _matches_definition(named_index, spec):
                raise IndexReadinessError(
                    f"Required index '{spec.name}' has a conflicting or incomplete definition."
                )
            conflicting_index = next(
                (
                    index
                    for index in actual_indexes
                    if index.get("name") != spec.name
                    and tuple(index.get("key", {}).items()) == spec.keys
                    and not _matches_definition(index, spec)
                ),
                None,
            )
            if conflicting_index is not None:
                raise IndexReadinessError(
                    f"Index '{spec.name}' conflicts with another index on the same keys."
                )
