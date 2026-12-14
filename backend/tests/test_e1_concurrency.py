"""Concurrency guarantees for the in-process court interval registry."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.contracts.booking import TimeInterval
from app.contracts.errors import ConflictError
from app.e1_concurrency import InMemoryConcurrencyService


def interval(start: int, end: int) -> TimeInterval:
    base = datetime(2030, 1, 1, tzinfo=timezone.utc)
    return TimeInterval(start=base + timedelta(minutes=start), end=base + timedelta(minutes=end))


@pytest.mark.asyncio
async def test_adjacent_and_different_court_intervals_can_be_acquired() -> None:
    service = InMemoryConcurrencyService()

    first = await service.acquire(interval(0, 60), "court-a")
    adjacent = await service.acquire(interval(60, 90), "court-a")
    other_court = await service.acquire(interval(0, 60), "court-b")

    await service.release(first)
    await service.release(adjacent)
    await service.release(other_court)


@pytest.mark.asyncio
async def test_overlapping_interval_is_rejected_without_waiting() -> None:
    service = InMemoryConcurrencyService()
    token = await service.acquire(interval(0, 60), "court-a")

    with pytest.raises(ConflictError):
        await service.acquire(interval(59, 90), "court-a")

    await service.release(token)


@pytest.mark.asyncio
async def test_waiter_is_granted_after_release_and_invalid_token_is_rejected() -> None:
    service = InMemoryConcurrencyService()
    first = await service.acquire(interval(0, 60), "court-a")
    waiting = asyncio.create_task(service.acquire_with_wait(interval(30, 45), "court-a"))
    await asyncio.sleep(0)
    await service.release(first)
    second = await asyncio.wait_for(waiting, timeout=1)

    await service.release(second)
    with pytest.raises(ConflictError):
        await service.release(second)


@pytest.mark.asyncio
async def test_cancelled_waiter_is_removed_and_timeout_is_bounded() -> None:
    service = InMemoryConcurrencyService()
    token = await service.acquire(interval(0, 60), "court-a")
    waiting = asyncio.create_task(service.acquire_with_wait(interval(10, 20), "court-a", 1))
    await asyncio.sleep(0)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting

    with pytest.raises(asyncio.TimeoutError):
        await service.acquire_with_wait(interval(10, 20), "court-a", 0.01)
    await service.release(token)


@pytest.mark.asyncio
async def test_queue_capacity_is_enforced() -> None:
    service = InMemoryConcurrencyService(queue_limit=1)
    token = await service.acquire(interval(0, 60), "court-a")
    first = asyncio.create_task(service.acquire_with_wait(interval(10, 20), "court-a", 1))
    await asyncio.sleep(0)

    with pytest.raises(ConflictError, match="queue is full"):
        await service.acquire_with_wait(interval(15, 25), "court-a", 1)

    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    await service.release(token)
