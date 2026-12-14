"""In-process interval protection for booking coordination."""

import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass
from abc import ABC, abstractmethod
from uuid import uuid4

from app.contracts.booking import LockToken, TimeInterval, intervals_overlap
from app.contracts.errors import ConflictError


@dataclass
class _Waiter:
    interval: TimeInterval
    future: asyncio.Future[LockToken]


class ConcurrencyService(ABC):
    """Interface implemented by the process-local interval registry."""

    @abstractmethod
    async def acquire(self, interval: TimeInterval, resource_id: str) -> LockToken:
        raise NotImplementedError

    @abstractmethod
    async def acquire_with_wait(
        self,
        interval: TimeInterval,
        resource_id: str,
        timeout: float = 3.0,
    ) -> LockToken:
        raise NotImplementedError

    @abstractmethod
    async def release(self, token: LockToken) -> None:
        raise NotImplementedError


class InMemoryConcurrencyService(ConcurrencyService):
    """Protect overlapping court intervals within one FastAPI process."""

    def __init__(self, queue_limit: int = 64) -> None:
        if queue_limit < 1:
            raise ValueError("queue_limit must be positive")
        self._mutex = asyncio.Lock()
        self._active: dict[str, dict[str, TimeInterval]] = defaultdict(dict)
        self._queues: dict[str, deque[_Waiter]] = defaultdict(deque)
        self._queue_limit = queue_limit

    async def acquire(self, interval: TimeInterval, resource_id: str) -> LockToken:
        self._validate_resource(resource_id)
        async with self._mutex:
            queue = self._queues[resource_id]
            if queue or self._conflicts(resource_id, interval):
                raise ConflictError("The requested interval is currently being booked.")
            return self._grant(resource_id, interval)

    async def acquire_with_wait(
        self,
        interval: TimeInterval,
        resource_id: str,
        timeout: float = 3.0,
    ) -> LockToken:
        self._validate_resource(resource_id)
        if timeout <= 0:
            raise ValueError("timeout must be positive")

        loop = asyncio.get_running_loop()
        waiter = _Waiter(interval=interval, future=loop.create_future())
        async with self._mutex:
            queue = self._queues[resource_id]
            if not queue and not self._conflicts(resource_id, interval):
                return self._grant(resource_id, interval)
            if len(queue) >= self._queue_limit:
                raise ConflictError("The booking wait queue is full.")
            queue.append(waiter)

        try:
            return await asyncio.wait_for(waiter.future, timeout=timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            async with self._mutex:
                queue = self._queues[resource_id]
                if waiter in queue:
                    queue.remove(waiter)
                elif waiter.future.done() and not waiter.future.cancelled():
                    token = waiter.future.result()
                    self._release_locked(token)
                if not waiter.future.done():
                    waiter.future.cancel()
                self._grant_waiters(resource_id)
            raise

    async def release(self, token: LockToken) -> None:
        async with self._mutex:
            self._release_locked(token)
            self._grant_waiters(token.resource_id)

    def _grant(self, resource_id: str, interval: TimeInterval) -> LockToken:
        token = LockToken(
            token_id=uuid4(),
            resource_id=resource_id,
            interval=interval,
        )
        self._active[resource_id][str(token.token_id)] = interval
        return token

    def _release_locked(self, token: LockToken) -> None:
        current = self._active.get(token.resource_id, {}).get(str(token.token_id))
        if current != token.interval:
            raise ConflictError("The lock token is invalid or has already been released.")
        del self._active[token.resource_id][str(token.token_id)]
        if not self._active[token.resource_id]:
            del self._active[token.resource_id]

    def _conflicts(self, resource_id: str, interval: TimeInterval) -> bool:
        return any(
            intervals_overlap(interval, active)
            for active in self._active.get(resource_id, {}).values()
        )

    def _grant_waiters(self, resource_id: str) -> None:
        queue = self._queues.get(resource_id)
        if not queue:
            return
        while queue:
            waiter = queue[0]
            if waiter.future.cancelled():
                queue.popleft()
                continue
            if self._conflicts(resource_id, waiter.interval):
                break
            queue.popleft()
            waiter.future.set_result(self._grant(resource_id, waiter.interval))
        if not queue:
            self._queues.pop(resource_id, None)

    @staticmethod
    def _validate_resource(resource_id: str) -> None:
        if not resource_id or not resource_id.strip():
            raise ValueError("resource_id must not be empty")
