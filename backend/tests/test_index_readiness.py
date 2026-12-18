from typing import Any

import pytest

from app.e3_persistence.index_readiness import (
    REQUIRED_INDEXES,
    initialize_database_indexes,
)


class AsyncIndexCursor:
    def __init__(self, indexes: list[dict[str, Any]]) -> None:
        self.indexes = indexes

    def __aiter__(self):
        async def iterate():
            for index in self.indexes:
                yield index

        return iterate()


class AsyncIndexCollection:
    def __init__(self) -> None:
        self.indexes: list[dict[str, Any]] = []
        self.list_indexes_calls = 0

    async def create_index(self, keys, **options):
        index = {"name": options["name"], "key": dict(keys)}
        index.update({key: value for key, value in options.items() if key != "name"})
        self.indexes = [
            existing for existing in self.indexes if existing["name"] != options["name"]
        ]
        self.indexes.append(index)
        return options["name"]

    async def list_indexes(self):
        self.list_indexes_calls += 1
        return AsyncIndexCursor(self.indexes)


class AsyncIndexDatabase:
    def __init__(self) -> None:
        self.collections: dict[str, AsyncIndexCollection] = {}

    def __getitem__(self, name: str) -> AsyncIndexCollection:
        if name not in self.collections:
            self.collections[name] = AsyncIndexCollection()
        return self.collections[name]


@pytest.mark.asyncio
async def test_index_readiness_awaits_list_indexes_before_async_iteration() -> None:
    database = AsyncIndexDatabase()

    await initialize_database_indexes(database)

    expected_collections = {spec.collection for spec in REQUIRED_INDEXES}
    assert set(database.collections) == expected_collections
    assert all(
        collection.list_indexes_calls == 1
        for collection in database.collections.values()
    )
