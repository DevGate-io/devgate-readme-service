import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.domain.errors import GenerationLocked
from app.workers.tasks import generate_readme_task


@pytest.mark.parametrize("locked", [False, True])
def test_worker_disposes_connections_on_the_task_loop(monkeypatch, locked):
    loops = []
    disposed_on = []

    async def run(_generation_id):
        loops.append(asyncio.get_running_loop())
        if locked:
            raise GenerationLocked("service:main")

    async def dispose():
        disposed_on.append(asyncio.get_running_loop())

    mark_failed = AsyncMock(side_effect=run if not locked else None)
    worker_container = SimpleNamespace(
        generation_runner=SimpleNamespace(run=run, mark_failed=mark_failed),
        database=SimpleNamespace(dispose=dispose),
    )
    monkeypatch.setattr("app.container.get_container", lambda: worker_container)

    for _ in range(2):
        generation_id = uuid.uuid4()
        generate_readme_task.push_request(retries=generate_readme_task.max_retries)
        try:
            generate_readme_task.run(str(generation_id))
        finally:
            generate_readme_task.pop_request()

    assert loops == disposed_on
    assert loops[0] is not loops[1]
    assert mark_failed.await_count == (2 if locked else 0)
