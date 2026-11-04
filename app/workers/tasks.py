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
    from app.container import get_container
    from app.domain.errors import GenerationLocked

    service = get_container().generation_service
    parsed_id = uuid.UUID(generation_id)
    try:
        asyncio.run(service.run(parsed_id))
    except GenerationLocked as exc:
        # Another worker owns the service/branch lock; retry instead of failing.
        if self.request.retries >= self.max_retries:
            asyncio.run(
                service.mark_failed(
                    parsed_id,
                    "generation_locked",
                    "generation could not acquire the service/branch lock",
                )
            )
            return
        raise self.retry(exc=exc, countdown=60) from exc
