"""Cross-process locking port (one generation per service/branch at a time)."""

from typing import Protocol


class DistributedLock(Protocol):
    async def release(self) -> None: ...


class LockManager(Protocol):
    async def try_acquire(self, key: str) -> DistributedLock | None:
        """Return the held lock, or ``None`` when another process owns ``key``."""
        ...
