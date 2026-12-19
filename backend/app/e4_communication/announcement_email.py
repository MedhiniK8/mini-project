"""Background fan-out from published announcements into the email outbox."""

import asyncio
import logging
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import PyMongoError

from app.config import Settings
from app.e3_persistence.announcement_email_campaigns import process_announcement_email_batch

_LOGGER = logging.getLogger(__name__)
_POLL_SECONDS = 5.0


async def announcement_email_campaign_loop(
    database: AsyncDatabase[dict[str, Any]], settings: Settings
) -> None:
    """Continuously queue bounded recipient batches, recovering leases after restarts."""
    _LOGGER.info("Announcement email campaign worker started: poll_seconds=%s", _POLL_SECONDS)
    while True:
        try:
            processed = await process_announcement_email_batch(database, settings)
            if processed:
                _LOGGER.info("Announcement email campaign batches queued: count=%s", processed)
        except PyMongoError as error:
            _LOGGER.warning(
                "Announcement email campaign deferred: category=mongodb_operation_failed "
                "error_type=%s",
                type(error).__name__,
            )
        except Exception as error:
            _LOGGER.error(
                "Announcement email campaign deferred: category=campaign_processing_failed "
                "error_type=%s",
                type(error).__name__,
            )
        await asyncio.sleep(_POLL_SECONDS)
