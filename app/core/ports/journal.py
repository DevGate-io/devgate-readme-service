"""Generation journal port: append-only diagnostic events of one run."""

import uuid
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from app.domain.enums import GenerationEventLevel


class GenerationJournal(Protocol):
    async def record(
        self,
        generation_id: uuid.UUID,
        code: str,
        *,
        level: GenerationEventLevel = "info",
        stage: str | None = None,
        message: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None: ...

    def stage(self, generation_id: uuid.UUID, stage: str) -> AbstractAsyncContextManager[None]: ...
