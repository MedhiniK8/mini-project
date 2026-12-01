"""E1 concurrency engine package; synchronization methods are not implemented yet."""

from abc import ABC, abstractmethod

from app.contracts.booking import LockToken, TimeInterval


class ConcurrencyService(ABC):
    """Intended shared synchronization interface; no locks are granted by this skeleton."""

    @abstractmethod
    async def acquire(self, interval: TimeInterval, resource_id: str) -> LockToken:
        """Acquire a lock without waiting."""

    @abstractmethod
    async def acquire_with_wait(
        self,
        interval: TimeInterval,
        resource_id: str,
        timeout: float = 3.0,
    ) -> LockToken:
        """Acquire a lock while waiting for at most the configured timeout."""

    @abstractmethod
    async def release(self, token: LockToken) -> None:
        """Release a previously acquired lock."""
