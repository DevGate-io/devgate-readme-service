"""Persisted append-only journal of generation events (best-effort)."""

import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from app.application.ports import UnitOfWorkFactory
from app.application.services.generation.aborts import StepSkipped
from app.domain.enums import GenerationEventLevel
from app.domain.models import GenerationEvent

logger = logging.getLogger(__name__)
MAX_MESSAGE_LENGTH = 2000


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


class SqlGenerationJournal:
    """Writes through a short independent unit of work so events are visible immediately.

    A journal failure is logged and swallowed: diagnostics must never change the
    outcome of a generation.
    """

    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def record(
        self,
        generation_id: uuid.UUID,
        code: str,
        *,
        level: GenerationEventLevel = "info",
        stage: str | None = None,
        message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        try:
            async with self._uow_factory() as uow:
                uow.generation_events.add(
                    GenerationEvent.record(
                        generation_id=generation_id,
                        code=code,
                        level=level,
                        stage=stage,
                        message=message[:MAX_MESSAGE_LENGTH] if message else None,
                        details=details,
                    )
                )
                await uow.commit()
        except Exception:
            logger.exception("Failed to persist generation event %s", code)

    @asynccontextmanager
    async def stage(self, generation_id: uuid.UUID, stage: str) -> AsyncIterator[None]:
        started = time.perf_counter()
        await self.record(generation_id, "stage_started", stage=stage)
        try:
            yield
        except StepSkipped as exc:
            await self.record(
                generation_id,
                "stage_finished",
                stage=stage,
                details={
                    "duration_ms": _elapsed_ms(started),
                    "aborted": True,
                    "reason": exc.reason,
                },
            )
            raise
        except Exception as exc:
            await self.record(
                generation_id,
                "stage_failed",
                level="error",
                stage=stage,
                message=str(exc),
                details={
                    "duration_ms": _elapsed_ms(started),
                    "error_type": type(exc).__name__,
                },
            )
            raise
        else:
            await self.record(
                generation_id,
                "stage_finished",
                stage=stage,
                details={"duration_ms": _elapsed_ms(started)},
            )
