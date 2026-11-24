"""Context collection use case: catalog + repository → facts, files and provenance."""

from collections.abc import Sequence
from typing import Any

from app.application.services.context.analysis import RepositoryAnalyzer, RepositoryFacts
from app.application.services.context.catalog import CatalogContextLoader, CatalogSnapshot
from app.application.services.context.models import (
    CollectedContext,
    ContextLimits,
    ContextRequest,
    FetchedFile,
    RepositoryRef,
)
from app.application.services.context.repository import RepositoryContextLoader


class ContextService:
    def __init__(
        self,
        catalog: CatalogContextLoader,
        repository: RepositoryContextLoader,
        analyzer: RepositoryAnalyzer,
        limits: ContextLimits,
    ) -> None:
        self._catalog = catalog
        self._repository = repository
        self._analyzer = analyzer
        self._limits = limits

    async def collect(self, request: ContextRequest) -> CollectedContext:
        catalog = await self._catalog.load(request.service_id, request.auth_header)
        snapshot = await self._repository.load(
            request.repository,
            output_path=request.output_path,
            auth_header=request.auth_header,
            push_commits=request.push_commits,
        )
        analysis = self._analyzer.analyze(snapshot.tree, snapshot.files)
        notes = snapshot.notes
        files = self._within_token_budget(snapshot.files, notes)

        return CollectedContext(
            facts=self._facts(catalog, analysis, request.repository),
            files=files,
            commits=[commit.to_prompt() for commit in snapshot.commits],
            existing_readme=snapshot.existing_readme,
            base_content_sha=snapshot.base_content_sha,
            sources={
                "files": [item.to_source() for item in snapshot.files],
                "commits": [commit.to_source() for commit in snapshot.commits],
                "existingReadme": bool(snapshot.existing_readme),
                "notes": notes,
                "treeEntries": len(snapshot.tree),
            },
        )

    @staticmethod
    def _facts(
        catalog: CatalogSnapshot, analysis: RepositoryFacts, ref: RepositoryRef
    ) -> dict[str, Any]:
        service, project, team = catalog.service, catalog.project, catalog.team
        language = (service.get("language") or analysis.language or "").strip() or None
        return {
            "name": service.get("name") or ref.repo_full_name.split("/")[-1],
            "description": service.get("description") or "",
            "slug": service.get("slug") or "",
            "language": language,
            "tags": service.get("tags") or [],
            "dependencies": analysis.dependencies,
            "env_keys": analysis.env_keys,
            "tree_summary": analysis.tree_summary,
            "install_command": analysis.install_command,
            "run_command": analysis.run_command,
            "commands": [command.to_dict() for command in analysis.commands],
            "repo_url": service.get("repoUrl") or "",
            "docs_url": service.get("docsUrl") or "",
            "project_name": project.get("name") or "",
            "project_description": project.get("description") or "",
            "team_name": team.get("name") or "",
            "team_slug": team.get("slug") or "",
            "branch": ref.branch,
            "repo_full_name": ref.repo_full_name,
            "environment_count": len(service.get("environments") or []),
            "health": service.get("health") or "unknown",
        }

    def _within_token_budget(
        self, files: Sequence[FetchedFile], notes: list[str]
    ) -> list[dict[str, Any]]:
        max_chars = self._limits.max_prompt_chars
        total = 0
        kept: list[dict[str, Any]] = []
        for item in files:
            size = len(item.content)
            if total + size > max_chars:
                notes.append(f"Файл {item.path} не включён в prompt из-за лимита токенов.")
                continue
            total += size
            kept.append(item.to_prompt())
        return kept
