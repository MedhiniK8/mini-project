import asyncio
import logging

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.e4_communication import email_worker
from app.main import _configure_application_logging, create_app


class FakeMongoManager:
    def __init__(self, database):
        self.database = database
        self.ready = False
        self.closed = False

    async def start(self):
        return None

    def mark_indexes_ready(self, ready):
        self.ready = ready

    async def close(self):
        self.closed = True


def test_email_worker_starts_and_stops_with_app_lifespan_without_provider(
    monkeypatch, caplog,
) -> None:
    caplog.set_level("INFO")
    database = object()
    manager = FakeMongoManager(database)
    started = []
    stopped = []

    async def no_indexes(_database):
        return None

    async def no_announcement_expiry_migration(_database):
        return None

    async def waiting_loop(*args):
        started.append(args)
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(args)

    monkeypatch.setattr("app.main.initialize_database_indexes", no_indexes)
    monkeypatch.setattr("app.main.extend_announcement_expiry_through_event", no_announcement_expiry_migration)
    monkeypatch.setattr("app.main._calendar_outbox_loop", waiting_loop)
    monkeypatch.setattr("app.main.email_outbox_loop", waiting_loop)
    monkeypatch.setattr("app.main._announcement_cleanup_loop", waiting_loop)
    monkeypatch.setattr("app.main.announcement_email_campaign_loop", waiting_loop)
    settings = Settings(_env_file=None, mongodb_uri="mongodb://unused")

    with TestClient(create_app(settings, manager)):
        assert manager.ready is True
        assert len(started) == 4
        assert logging.getLogger("app").level == logging.INFO

    assert manager.closed is True
    assert manager.ready is False
    assert len(stopped) == 4
    assert "Background workers scheduled" in caplog.text


def test_email_worker_is_not_started_when_mongodb_is_unavailable(monkeypatch) -> None:
    manager = FakeMongoManager(None)
    started = []

    async def should_not_start(*args):
        started.append(args)

    monkeypatch.setattr("app.main.email_outbox_loop", should_not_start)
    with TestClient(create_app(Settings(_env_file=None), manager)):
        assert manager.ready is False

    assert started == []
    assert manager.closed is True


def test_application_info_logs_have_a_stderr_handler_without_root_handlers():
    root_logger = logging.getLogger()
    application_logger = logging.getLogger("app")
    original_root_handlers = root_logger.handlers[:]
    original_app_handlers = application_logger.handlers[:]
    original_app_level = application_logger.level
    original_propagate = application_logger.propagate
    try:
        root_logger.handlers.clear()
        application_logger.handlers.clear()
        _configure_application_logging()

        assert application_logger.level == logging.INFO
        assert application_logger.propagate is False
        assert len(application_logger.handlers) == 1
        assert isinstance(application_logger.handlers[0], logging.StreamHandler)
    finally:
        application_logger.handlers.clear()
        application_logger.handlers.extend(original_app_handlers)
        application_logger.setLevel(original_app_level)
        application_logger.propagate = original_propagate
        root_logger.handlers.clear()
        root_logger.handlers.extend(original_root_handlers)


def test_email_worker_logs_start_and_shutdown_without_sensitive_values(
    monkeypatch, caplog
) -> None:
    caplog.set_level("INFO")
    settings = Settings(
        _env_file=None,
        brevo_api_key="test-api-key",
        brevo_sender_email="sender@example.com",
        brevo_sender_name="CourtSide",
    )

    async def cancel_on_first_poll(*_args, **_kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(email_worker, "deliver_email_batch", cancel_on_first_poll)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(email_worker.email_outbox_loop(object(), settings))

    assert "Email worker started: provider_configured=True" in caplog.text
    assert "Email worker stopped: reason=shutdown" in caplog.text
    assert "test-api-key" not in caplog.text
    assert "sender@example.com" not in caplog.text
