"""Background task queue port."""

import uuid
from typing import Protocol


class TaskQueue(Protocol):
    async def enqueue_generation(self, generation_id: uuid.UUID) -> None: ...
