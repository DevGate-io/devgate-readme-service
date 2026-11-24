"""Concurrent file download with secret scrubbing and size limits."""

import asyncio
from collections.abc import Sequence

from app.application.ports import RepositoryFileReader
from app.application.services.context.env_file import EnvExampleFile
from app.application.services.context.models import MAX_FILE_CHARS, FetchedFile, RepositoryRef
from app.domain.errors import UpstreamError


class _ByteBudget:
    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._used = 0

    @property
    def exhausted(self) -> bool:
        return self._used >= self._limit

    def consume(self, amount: int) -> None:
        self._used += amount


class ContextFileFetcher:
    CONCURRENCY = 5

    def __init__(self, repository: RepositoryFileReader, max_bytes: int) -> None:
        self._repository = repository
        self._max_bytes = max_bytes

    async def fetch(
        self, ref: RepositoryRef, auth_header: str, paths: Sequence[str]
    ) -> tuple[list[FetchedFile], list[str]]:
        budget = _ByteBudget(self._max_bytes)
        semaphore = asyncio.Semaphore(self.CONCURRENCY)
        results = await asyncio.gather(
            *(self._fetch_one(ref, auth_header, path, budget, semaphore) for path in paths)
        )

        files: list[FetchedFile] = []
        notes: list[str] = []
        for item, note in results:
            if item is not None:
                files.append(item)
            if note:
                notes.append(note)
        return files, notes

    async def _fetch_one(
        self,
        ref: RepositoryRef,
        auth_header: str,
        path: str,
        budget: _ByteBudget,
        semaphore: asyncio.Semaphore,
    ) -> tuple[FetchedFile | None, str | None]:
        if budget.exhausted:
            return None, f"Лимит контекста исчерпан, файл {path} не прочитан."
        async with semaphore:
            try:
                payload = await self._repository.get_file(
                    ref.integration_id,
                    ref.repo_full_name,
                    path,
                    ref.branch,
                    auth_header,
                    allow_not_found=True,
                )
            except UpstreamError as exc:
                return None, f"Файл {path} пропущен: {exc.detail}"

        if not isinstance(payload, dict) or not isinstance(payload.get("content"), str):
            return None, None

        content: str = payload["content"]
        if EnvExampleFile.matches(path):
            content = EnvExampleFile.sanitize(content)
        if len(content) > MAX_FILE_CHARS:
            content = content[:MAX_FILE_CHARS] + "\n... (truncated)\n"
        budget.consume(len(content.encode("utf-8")))
        return FetchedFile(path=path, content=content, declared_bytes=payload.get("size")), None
