"""Import and MongoDB lifecycle tests without a live database."""

import asyncio

from app.config import Settings
from app.e1_concurrency import ConcurrencyService
from app.e2_allocation import __name__ as e2_package
from app.e3_persistence.mongo import MongoConnectionManager
from app.e4_communication import __name__ as e4_package


def test_engine_packages_import() -> None:
    assert ConcurrencyService is not None
    assert e2_package == "app.e2_allocation"
    assert e4_package == "app.e4_communication"


def test_unconfigured_mongo_lifecycle_does_not_create_client() -> None:
    def unexpected_factory(*args, **kwargs):
        raise AssertionError("client factory must not run when URI is absent")

    manager = MongoConnectionManager(
        Settings(_env_file=None, mongodb_uri=None),
        unexpected_factory,
    )
    asyncio.run(manager.start())

    assert manager.database is None

    asyncio.run(manager.close())


def test_configured_mongo_lifecycle_uses_injected_client_and_closes_it() -> None:
    class FakeDatabase:
        async def command(self, command: str) -> dict[str, str]:
            return {"ok": "1"}

    class FakeClient:
        def __init__(self) -> None:
            self.closed = False

        def __getitem__(self, database_name: str) -> FakeDatabase:
            assert database_name == "test_db"
            return FakeDatabase()

        async def close(self) -> None:
            self.closed = True

    clients = []

    def fake_factory(uri: str, **kwargs) -> FakeClient:
        assert uri == "mongodb://example.invalid"
        assert kwargs["serverSelectionTimeoutMS"] == 2000
        client = FakeClient()
        clients.append(client)
        return client

    manager = MongoConnectionManager(
        Settings(
            _env_file=None,
            mongodb_uri="mongodb://example.invalid",
            mongodb_database="test_db",
            mongodb_connect_timeout_ms=2000,
        ),
        fake_factory,
    )

    async def exercise_lifecycle() -> None:
        await manager.start()
        assert manager.database is not None
        await manager.ping()
        await manager.close()

    asyncio.run(exercise_lifecycle())

    assert len(clients) == 1
    assert clients[0].closed
    assert manager.database is None
