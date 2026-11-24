"""Early exits of the generation pipeline.

A step raises ``StepFailed`` or ``StepSkipped``; the pipeline asks the exception
to record itself, so every early exit is persisted the same way.
"""

from typing import TYPE_CHECKING

from app.application.ports import UnitOfWork
from app.domain.models import ReadmeGeneration

if TYPE_CHECKING:
    from app.application.services.generation.outcomes import GenerationOutcomes


class GenerationAborted(Exception):
    def __init__(self, reason: str, message: str | None = None) -> None:
        super().__init__(message or reason)
        self.reason = reason

    async def record(
        self, outcomes: "GenerationOutcomes", uow: UnitOfWork, generation: ReadmeGeneration
    ) -> None:
        raise NotImplementedError


class StepFailed(GenerationAborted):
    async def record(
        self, outcomes: "GenerationOutcomes", uow: UnitOfWork, generation: ReadmeGeneration
    ) -> None:
        await outcomes.fail(uow, generation, self.reason, str(self))


class StepSkipped(GenerationAborted):
    async def record(
        self, outcomes: "GenerationOutcomes", uow: UnitOfWork, generation: ReadmeGeneration
    ) -> None:
        await outcomes.skip(uow, generation, self.reason)
