"""Celery-backed ``TaskQueue``."""

import asyncio
import uuid


class CeleryTaskQueue:
    async def enqueue_generation(self, generation_id: uuid.UUID) -> None:
        # Imported lazily: the worker module imports the container at task time.
        from app.workers.tasks import generate_readme_task

        await asyncio.to_thread(generate_readme_task.delay, str(generation_id))
