"""Repository snapshot: tree, current README, selected files and recent commits."""

from dataclasses import dataclass
from typing import Any

from app.application.ports import RepositoryReader
from app.application.services.context.commits import CommitSummary
from app.application.services.context.fetcher import ContextFileFetcher
from app.application.services.context.models import FetchedFile, RepositoryRef
from app.application.services.context.selection import ContextFileSelector
from app.application.services.context.tree import RepositoryTree
from app.domain.errors import ContextError, UpstreamError


@dataclass(slots=True)
class RepositorySnapshot:
    tree: RepositoryTree
    files: list[FetchedFile]
    commits: list[CommitSummary]
    existing_readme: str | None
    base_content_sha: str | None
    notes: list[str]


class RepositoryContextLoader:
    README_CANDIDATES = ("README.md", "README.MD", "readme.md")

    def __init__(
        self,
        repository: RepositoryReader,
        selector: ContextFileSelector,
        fetcher: ContextFileFetcher,
    ) -> None:
        self._repository = repository
        self._selector = selector
        self._fetcher = fetcher

    async def load(
        self,
        ref: RepositoryRef,
        *,
        output_path: str,
        auth_header: str,
        push_commits: list[dict[str, Any]] | None,
    ) -> RepositorySnapshot:
        try:
            tree_payload = await self._repository.get_tree(
                ref.integration_id, ref.repo_full_name, ref.branch, auth_header
            )
        except UpstreamError as exc:
            raise ContextError(f"cannot read repository tree: {exc.detail}") from exc

        tree = RepositoryTree.from_payload(tree_payload)
        notes: list[str] = []
        if tree.truncated:
            notes.append("Дерево репозитория было усечено провайдером.")

        existing_readme, base_content_sha = await self._current_readme(
            ref, output_path, auth_header, notes
        )
        files, fetch_notes = await self._fetcher.fetch(
            ref, auth_header, self._selector.select(tree)
        )
        notes.extend(fetch_notes)
        commits = await self._commits(ref, auth_header, push_commits, notes)

        return RepositorySnapshot(
            tree=tree,
            files=files,
            commits=commits,
            existing_readme=existing_readme,
            base_content_sha=base_content_sha,
            notes=notes,
        )

    async def _current_readme(
        self, ref: RepositoryRef, output_path: str, auth_header: str, notes: list[str]
    ) -> tuple[str | None, str | None]:
        """Target file (its blob SHA guards the optimistic commit) or a README fallback."""
        target: dict[str, Any] | None = None
        try:
            target = await self._get_file(ref, output_path, auth_header)
        except UpstreamError as exc:
            notes.append(f"Не удалось прочитать целевой файл {output_path}: {exc.detail}")

        existing = target.get("content") if isinstance(target, dict) else None
        base_sha = target.get("sha") if isinstance(target, dict) else None
        if existing:
            return existing, base_sha

        for candidate in self.README_CANDIDATES:
            if candidate == output_path:
                continue
            try:
                readme = await self._get_file(ref, candidate, auth_header)
            except UpstreamError:
                continue
            if isinstance(readme, dict) and readme.get("content"):
                notes.append(
                    f"Для контекста прочитан {candidate}; целевой файл {output_path} отсутствует."
                )
                return readme["content"], base_sha
        return existing, base_sha

    async def _commits(
        self,
        ref: RepositoryRef,
        auth_header: str,
        push_commits: list[dict[str, Any]] | None,
        notes: list[str],
    ) -> list[CommitSummary]:
        commits = CommitSummary.many(push_commits)
        if commits:
            return commits
        try:
            return CommitSummary.many(
                await self._repository.list_commits(
                    ref.integration_id, ref.repo_full_name, ref.branch, auth_header, per_page=20
                )
            )
        except UpstreamError as exc:
            notes.append(f"Не удалось получить историю коммитов: {exc.detail}")
            return []

    async def _get_file(
        self, ref: RepositoryRef, path: str, auth_header: str
    ) -> dict[str, Any] | None:
        return await self._repository.get_file(
            ref.integration_id,
            ref.repo_full_name,
            path,
            ref.branch,
            auth_header,
            allow_not_found=True,
        )
