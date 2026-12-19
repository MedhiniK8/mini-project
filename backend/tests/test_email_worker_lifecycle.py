import asyncio

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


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
    monkeypatch,
) -> None:
    database = object()
    manager = FakeMongoManager(database)
    started = []
    stopped = []

    async def no_indexes(_database):
        return None

    async def waiting_loop(*args):
        started.append(args)
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(args)

    monkeypatch.setattr("app.main.initialize_database_indexes", no_indexes)
    monkeypatch.setattr("app.main._calendar_outbox_loop", waiting_loop)
    monkeypatch.setattr("app.main.email_outbox_loop", waiting_loop)
    settings = Settings(_env_file=None, mongodb_uri="mongodb://unused")

    with TestClient(create_app(settings, manager)):
        assert manager.ready is True
        assert len(started) == 2

    assert manager.closed is True
    assert manager.ready is False
    assert len(stopped) == 2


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
