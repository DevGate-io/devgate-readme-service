"""Commit a generated README back to the repository through integration-service."""

from dataclasses import dataclass
from typing import Literal

from app.application.ports import GenerationJournal, RepositoryWriter, UnitOfWork
from app.application.services.audit_trail import AuditTrail
from app.domain.errors import UpstreamError
from app.domain.models import ReadmeGeneration, ReadmeSettings

CommitOutcome = Literal["committed", "no_changes", "failed"]


@dataclass(frozen=True, slots=True)
class CommitResult:
    outcome: CommitOutcome
    error: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class CommitAuthor:
    name: str
    email: str


class CommitService:
    """Optimistic commit: ``expectedContentSha`` is the blob read while collecting context.

    Uses ``generation.branch`` (never the current settings branch), skips identical
    content as ``no_changes`` and refuses to commit when a newer version exists.
    """

    def __init__(
        self,
        repository: RepositoryWriter,
        audit: AuditTrail,
        author: CommitAuthor,
        journal: GenerationJournal,
    ) -> None:
        self._repository = repository
        self._audit = audit
        self._author = author
        self._journal = journal

    async def commit(
        self,
        uow: UnitOfWork,
        generation: ReadmeGeneration,
        settings: ReadmeSettings,
        *,
        auth_header: str,
        actor_id: str,
        target_label: str,
    ) -> CommitResult:
        integration_id, repo = settings.integration_id, settings.repo_full_name
        if integration_id is None or not repo:
            return await self._failed(
                generation, "settings_incomplete", "readme settings have no repository target"
            )
        document = generation.document
        if document is None or not document.content:
            return await self._failed(generation, "no_content", "generation has no content")
        content = document.content

        if await uow.generations.newer_exists(generation):
            generation.skip("superseded")
            await self._journal.record(
                generation.id,
                "commit_skipped",
                level="warning",
                stage="commit",
                message="superseded",
                details={"reason": "superseded"},
            )
            return CommitResult(outcome="no_changes", reason="superseded")

        try:
            current = await self._repository.get_file(
                integration_id,
                repo,
                settings.output_path,
                generation.branch,
                auth_header,
                allow_not_found=True,
            )
        except UpstreamError as exc:
            return await self._failed(
                generation, "upstream_unavailable", f"cannot read target file: {exc.detail}"
            )

        if isinstance(current, dict) and current.get("content") == content:
            generation.skip("no_changes")
            await self._journal.record(
                generation.id,
                "commit_skipped",
                level="warning",
                stage="commit",
                message="no_changes",
                details={"reason": "no_changes"},
            )
            return CommitResult(outcome="no_changes", reason="no_changes")

        message = settings.commit_message_for(generation)
        generation.begin_commit(message)
        await self._journal.record(
            generation.id, "commit_started", stage="commit", details={"branch": generation.branch}
        )
        try:
            response = await self._repository.commit_file(
                integration_id,
                auth_header,
                project=repo,
                branch=generation.branch,
                path=settings.output_path,
                content=content,
                expected_content_sha=document.base_content_sha,
                message=message,
                author_name=self._author.name,
                author_email=self._author.email,
            )
        except UpstreamError as exc:
            reason = self._failure_reason(exc)
            result = await self._failed(generation, reason, f"commit failed: {exc.detail}")
            await self._audit.commit_failed(
                generation, actor_id=actor_id, target_label=target_label, reason=reason
            )
            return result

        commit_sha = str(response.get("commitSha") or "") or None
        generation.mark_committed(
            sha=commit_sha, url=response.get("commitUrl") or response.get("htmlUrl")
        )
        settings.record_commit(commit_sha, generation.id)
        await self._audit.committed(generation, actor_id=actor_id, target_label=target_label)
        await self._journal.record(
            generation.id,
            "committed",
            stage="commit",
            details={"sha": commit_sha, "url": generation.commit.url},
        )
        return CommitResult(outcome="committed")

    async def _failed(self, generation: ReadmeGeneration, reason: str, error: str) -> CommitResult:
        generation.mark_commit_failed(reason, error)
        await self._journal.record(
            generation.id,
            "commit_failed",
            level="error",
            stage="commit",
            message=error,
            details={"reason": reason},
        )
        return CommitResult(outcome="failed", error=error, reason=reason)

    @staticmethod
    def _failure_reason(exc: UpstreamError) -> str:
        detail = (exc.detail or "").lower()
        # integration-service answers with ProblemDetail(detail=<code>) and reuses 409 for
        # both a stale blob and a protected branch, so the detail code outranks the status.
        if "branch_protected" in detail:
            return "branch_protected"
        if exc.status_code == 409 or "content_conflict" in detail:
            return "content_conflict"
        if exc.status_code == 403:
            return "branch_protected"
        if exc.status_code == 401:
            return "integration_auth_failed"
        if exc.status_code == 404:
            return "repository_not_found"
        if exc.status_code == 429 or "rate limit" in detail:
            return "provider_rate_limited"
        return "commit_failed"
