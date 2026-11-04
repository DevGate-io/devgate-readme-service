"""Commit README back to the repository through integration-service."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.domain.content import content_sha256, make_diff  # noqa: F401 - re-exported helpers
from app.domain.errors import UpstreamError
from app.domain.models import ReadmeGeneration, ReadmeSettings
from app.domain.policies import (
    build_commit_message,
    commit_failure_reason,
    mark_generation_finished,
)
from app.infrastructure.clients import IntegrationClient
from app.infrastructure.messaging.audit import publish_audit

logger = logging.getLogger(__name__)

CommitOutcome = Literal["committed", "no_changes", "failed"]


@dataclass(slots=True)
class CommitResult:
    outcome: CommitOutcome
    error: str | None = None
    reason: str | None = None


class CommitService:
    def __init__(self, client: IntegrationClient) -> None:
        self._client = client

    async def commit(
        self,
        session: AsyncSession,
        generation: ReadmeGeneration,
        settings: ReadmeSettings,
        *,
        auth_header: str,
        actor_id: str,
        target_label: str,
    ) -> CommitResult:
        if not settings.integration_id or not settings.repo_full_name:
            return self._failed(
                generation, "settings_incomplete", "readme settings have no repository target"
            )
        if generation.document is None or not generation.document.content:
            return self._failed(generation, "no_content", "generation has no content")

        newer = await session.scalar(
            select(ReadmeGeneration.id)
            .where(
                ReadmeGeneration.service_id == generation.service_id,
                ReadmeGeneration.branch == generation.branch,
                ReadmeGeneration.version > generation.version,
                ReadmeGeneration.id != generation.id,
            )
            .limit(1)
        )
        if newer is not None:
            generation.execution.status = "skipped"
            generation.commit.status = "skipped"
            generation.execution.skip_reason = "superseded"
            generation.review.status = "superseded"
            generation.execution.finished_at = datetime.now(UTC)
            return CommitResult(outcome="no_changes", reason="superseded")

        try:
            current = await self._client.get_file(
                settings.integration_id,
                settings.repo_full_name,
                settings.output_path,
                generation.branch,
                auth_header,
                allow_not_found=True,
            )
        except UpstreamError as exc:
            return self._failed(
                generation,
                "upstream_unavailable",
                f"cannot read target file: {exc.detail}",
            )

        if isinstance(current, dict) and current.get("content") == generation.document.content:
            generation.execution.status = "skipped"
            generation.commit.status = "skipped"
            generation.execution.skip_reason = "no_changes"
            generation.execution.finished_at = datetime.now(UTC)
            return CommitResult(outcome="no_changes", reason="no_changes")

        cfg = get_settings()
        message = build_commit_message(settings, generation)
        generation.commit.status = "pending"
        generation.commit.message = message

        try:
            response = await self._client.commit_file(
                settings.integration_id,
                auth_header,
                project=settings.repo_full_name,
                branch=generation.branch,
                path=settings.output_path,
                content=generation.document.content,
                expected_content_sha=generation.document.base_content_sha,
                message=message,
                author_name=cfg.readme_commit_author_name,
                author_email=cfg.readme_commit_author_email,
            )
        except UpstreamError as exc:
            reason = commit_failure_reason(exc)
            generation.execution.status = "failed"
            generation.commit.status = "failed"
            generation.execution.skip_reason = reason
            generation.execution.error = f"commit failed: {exc.detail}"
            generation.execution.finished_at = datetime.now(UTC)
            await publish_audit(
                "readme.generation.failed",
                actor_id,
                "service",
                generation.service_id,
                target_label,
                {
                    "generationId": str(generation.id),
                    "stage": "commit",
                    "reason": reason,
                    "branch": generation.branch,
                    "provider": generation.llm.kind if generation.llm is not None else None,
                    "model": generation.llm.model if generation.llm is not None else None,
                    "reviewStatus": generation.review.status,
                    "error": generation.execution.error,
                },
            )
            return CommitResult(outcome="failed", error=generation.execution.error, reason=reason)

        commit_sha = str(response.get("commitSha") or "")
        generation.execution.status = "succeeded"
        generation.commit.status = "committed"
        generation.commit.sha = commit_sha or None
        generation.commit.url = response.get("commitUrl") or response.get("htmlUrl")
        generation.execution.skip_reason = None
        generation.execution.error = None
        generation.execution.finished_at = datetime.now(UTC)

        if commit_sha:
            settings.last_commit_sha = commit_sha
        settings.last_generation_id = generation.id
        settings.last_generated_at = datetime.now(UTC)

        await publish_audit(
            "readme.generated",
            actor_id,
            "service",
            generation.service_id,
            target_label,
            {
                "generationId": str(generation.id),
                "serviceId": str(generation.service_id),
                "branch": generation.branch,
                "provider": generation.llm.kind if generation.llm is not None else None,
                "model": generation.llm.model if generation.llm is not None else None,
                "reviewStatus": generation.review.status,
                "commitStatus": "committed",
                "commitSha": commit_sha or None,
                "commitUrl": generation.commit.url,
                "committed": True,
                "contentLength": len(generation.document.content),
            },
        )
        return CommitResult(outcome="committed")

    @staticmethod
    def _failed(generation: ReadmeGeneration, reason: str, error: str) -> CommitResult:
        mark_generation_finished(generation)
        generation.execution.status = "failed"
        generation.commit.status = "failed"
        generation.execution.skip_reason = reason
        generation.execution.error = error
        return CommitResult(outcome="failed", error=error, reason=reason)
