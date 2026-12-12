"""Persistence ports: repositories per aggregate and the unit of work that owns them.

Application services never build SQL; they ask repositories for entities and
mutate them through entity methods. The unit of work is the transaction
boundary (one SQLAlchemy session in the default adapter).
"""

import uuid
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol

from app.application.metrics import (
    CommitFailureCount,
    DurationHistogram,
    GenerationCount,
    LlmRequestCount,
    PushResultCount,
)
from app.domain.models import (
    GenerationEvent,
    LlmProvider,
    PushEvent,
    PushEventTarget,
    ReadmeGeneration,
    ReadmeSettings,
    ReadmeTemplate,
)
from app.domain.value_objects import LlmConfig


class GenerationRepository(Protocol):
    async def get(self, generation_id: uuid.UUID) -> ReadmeGeneration | None: ...

    async def execution_status(
        self, generation_id: uuid.UUID, *, for_update: bool = False
    ) -> str | None: ...

    def add(self, generation: ReadmeGeneration) -> None: ...

    async def next_version(self, service_id: uuid.UUID, branch: str) -> int: ...

    async def newer_exists(self, generation: ReadmeGeneration) -> bool: ...

    async def supersede_older(self, generation: ReadmeGeneration) -> None:
        """Mark uncommitted output of older versions on the same branch as superseded."""
        ...

    async def previous_content_sha(self, generation: ReadmeGeneration) -> str | None: ...

    async def latest_published(self, service_id: uuid.UUID) -> ReadmeGeneration | None:
        """Latest README that reached the repository (committed or unchanged)."""
        ...

    async def list_for_service(
        self, service_id: uuid.UUID, *, limit: int, offset: int
    ) -> Sequence[ReadmeGeneration]: ...

    async def count_for_service(self, service_id: uuid.UUID) -> int: ...

    async def has_active(self, service_id: uuid.UUID, branch: str) -> bool: ...

    async def last_created_at(self, service_id: uuid.UUID, branch: str) -> datetime | None: ...

    async def exists_for_source(
        self, service_id: uuid.UUID, branch: str, source_sha: str
    ) -> bool: ...


class SettingsRepository(Protocol):
    async def get(
        self, settings_id: uuid.UUID, *, for_update: bool = False
    ) -> ReadmeSettings | None: ...

    async def get_by_service(
        self, service_id: uuid.UUID, *, for_update: bool = False
    ) -> ReadmeSettings | None: ...

    async def reload(self, settings_id: uuid.UUID) -> ReadmeSettings | None:
        """Re-read from the database, overwriting the identity-map copy."""
        ...

    async def list_for_repository(
        self, integration_id: uuid.UUID, repo_full_name: str
    ) -> Sequence[ReadmeSettings]: ...

    def add(self, settings: ReadmeSettings) -> None: ...


class PushEventRepository(Protocol):
    async def find_delivery(
        self,
        *,
        delivery_id: str | None,
        integration_id: uuid.UUID,
        repo_full_name: str,
        ref: str,
        after_sha: str,
    ) -> PushEvent | None: ...

    async def latest_for_commit(self, repo_full_name: str, after_sha: str) -> PushEvent | None: ...

    def add(self, event: PushEvent) -> None: ...

    async def search(
        self,
        *,
        repo: str | None,
        service_id: uuid.UUID | None,
        target_status: str | None,
        limit: int,
        offset: int,
    ) -> Sequence[PushEvent]: ...

    async def targets_for(self, event_ids: Sequence[uuid.UUID]) -> Sequence[PushEventTarget]: ...

    async def get_target(self, target_id: uuid.UUID) -> PushEventTarget | None: ...

    async def find_target(
        self, push_event_id: uuid.UUID, service_id: uuid.UUID
    ) -> PushEventTarget | None: ...

    async def target_for_generation(self, generation_id: uuid.UUID) -> PushEventTarget | None: ...

    def add_target(self, target: PushEventTarget) -> None: ...


class TemplateRepository(Protocol):
    async def get(self, template_id: uuid.UUID) -> ReadmeTemplate | None: ...

    async def get_active(self, template_id: uuid.UUID) -> ReadmeTemplate | None: ...

    async def find_default(self) -> ReadmeTemplate | None: ...

    async def list_all(self, *, include_inactive: bool) -> Sequence[ReadmeTemplate]: ...

    async def name_taken(self, name: str, *, exclude_id: uuid.UUID | None = None) -> bool: ...

    async def clear_default(self) -> None: ...

    def add(self, template: ReadmeTemplate) -> None: ...


class ProviderRepository(Protocol):
    async def get(self, provider_id: uuid.UUID) -> LlmProvider | None: ...

    async def get_active(self, provider_id: uuid.UUID) -> LlmProvider | None: ...

    async def find_default(self) -> LlmProvider | None: ...

    async def list_all(self, *, include_inactive: bool) -> Sequence[LlmProvider]: ...

    async def name_taken(self, name: str, *, exclude_id: uuid.UUID | None = None) -> bool: ...

    async def clear_default(self) -> None: ...

    def add(self, provider: LlmProvider) -> None: ...


class GenerationEventRepository(Protocol):
    def add(self, event: GenerationEvent) -> None: ...

    async def list_for_generation(
        self, generation_id: uuid.UUID, *, limit: int
    ) -> Sequence[GenerationEvent]: ...


class LlmCacheRepository(Protocol):
    async def get(self, prompt_hash: str) -> str | None: ...

    async def put(self, prompt_hash: str, config: LlmConfig, response: str) -> None: ...


class MetricsRepository(Protocol):
    """Read-only aggregates over the whole history (see ``application.metrics``)."""

    async def generation_counts(self) -> list[GenerationCount]: ...

    async def generation_durations(self, buckets: Sequence[float]) -> list[DurationHistogram]: ...

    async def llm_requests(self) -> list[LlmRequestCount]: ...

    async def commit_failures(self) -> list[CommitFailureCount]: ...

    async def push_results(self) -> list[PushResultCount]: ...

    async def queue_depth(self) -> tuple[int, int]:
        """``(queued, running)`` generations."""
        ...


class UnitOfWork(Protocol):
    @property
    def generations(self) -> GenerationRepository: ...

    @property
    def settings(self) -> SettingsRepository: ...

    @property
    def push_events(self) -> PushEventRepository: ...

    @property
    def generation_events(self) -> GenerationEventRepository: ...

    @property
    def templates(self) -> TemplateRepository: ...

    @property
    def providers(self) -> ProviderRepository: ...

    @property
    def llm_cache(self) -> LlmCacheRepository: ...

    @property
    def metrics(self) -> MetricsRepository: ...

    async def flush(self) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...

    async def refresh(self, entity: object) -> None: ...


class UnitOfWorkFactory(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[UnitOfWork]: ...
