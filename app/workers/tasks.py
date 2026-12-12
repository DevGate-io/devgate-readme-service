import asyncio
import uuid
from typing import Any

from app.workers.celery_app import celery_app


@celery_app.task(  # type: ignore[untyped-decorator]
    bind=True,
    name="readme.generate",
    max_retries=10,
)
def generate_readme_task(self: Any, generation_id: str) -> None:
    asyncio.run(_run_generation(self, uuid.UUID(generation_id)))


async def _run_generation(task: Any, generation_id: uuid.UUID) -> None:
    from app.container import get_container
    from app.domain.errors import GenerationLocked

    container = get_container()
    runner = container.generation_runner
    try:
        await runner.run(generation_id)
    except GenerationLocked as exc:
        # Another worker owns the service/branch lock; retry instead of failing.
        if task.request.retries >= task.max_retries:
            await runner.mark_failed(
                generation_id,
                "generation_locked",
                "generation could not acquire the service/branch lock",
            )
            return
        raise task.retry(exc=exc, countdown=60) from exc
    finally:
        # The container is cached per process, but each Celery task has its own loop.
        await container.database.dispose()
