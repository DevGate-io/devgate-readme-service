"""PostgreSQL advisory locks (no-op on other dialects, e.g. SQLite in tests)."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.application.ports import DistributedLock


class _NoopLock:
    async def release(self) -> None:
        return None


class _AdvisoryLock:
    """Held on a dedicated connection so it survives the run's own transactions."""

    def __init__(self, connection: AsyncConnection, key: str) -> None:
        self._connection = connection
        self._key = key

    async def release(self) -> None:
        try:
            await self._connection.execute(
                text("SELECT pg_advisory_unlock(hashtextextended(:key, 0))"), {"key": self._key}
            )
        finally:
            await self._connection.close()


class AdvisoryLockManager:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def try_acquire(self, key: str) -> DistributedLock | None:
        if self._engine.dialect.name != "postgresql":
            return _NoopLock()
        connection = await self._engine.connect()
        try:
            acquired = await connection.scalar(
                text("SELECT pg_try_advisory_lock(hashtextextended(:key, 0))"), {"key": key}
            )
        except Exception:
            await connection.close()
            raise
        if not acquired:
            await connection.close()
            return None
        return _AdvisoryLock(connection, key)
