"""Context collection: strategies for manifests/commands and the orchestrating service."""

import json
import uuid

import pytest

from app.application.services.context import (
    CatalogContextLoader,
    CommandAnalyzer,
    ContextFileFetcher,
    ContextFileSelector,
    ContextLimits,
    ContextRequest,
    ContextService,
    DependencyAnalyzer,
    DependencyParser,
    FetchedFile,
    RepositoryAnalyzer,
    RepositoryContextLoader,
    RepositoryRef,
)
from app.application.services.context.dependencies import DEFAULT_DEPENDENCY_PARSERS
from app.domain.errors import ContextError, UpstreamError

FILES = {
    "package.json": json.dumps({"dependencies": {"react": "1"}, "scripts": {"dev": "vite"}}),
    "pyproject.toml": '[project]\ndependencies = ["fastapi>=0.1", "React"]\n',
    "Makefile": "run:\n\tpython -m app\n",
    ".env.example": "DATABASE_URL=postgres://user:secret@db/x\n# note\n",
    "readme.md": "# Previous\n",
}


class FakeCatalog:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    async def get_service(self, service_id, auth_header):
        if self.fail:
            raise UpstreamError("catalog-service", 503, "down")
        return {"name": "Payments API", "tags": ["payments"]}

    async def get_project(self, project_id, auth_header):
        return {}


class FakeTeams:
    async def get_team(self, team_id, auth_header):
        return {}


class FakeRepository:
    async def get_tree(self, integration_id, project, ref, auth_header):
        return {
            "entries": [{"path": path, "type": "blob"} for path in FILES] + [{"path": "yarn.lock"}]
        }

    async def get_file(
        self, integration_id, project, path, ref, auth_header, *, allow_not_found=False
    ):
        content = FILES.get(path)
        return {"content": content, "sha": f"sha-{path}"} if content is not None else None

    async def list_commits(self, integration_id, project, ref, auth_header, *, per_page=20):
        return [{"sha": "c" * 40, "message": "feat: first"}]


def _service(catalog: FakeCatalog | None = None) -> ContextService:
    repository = FakeRepository()
    limits = ContextLimits()
    return ContextService(
        catalog=CatalogContextLoader(catalog or FakeCatalog(), FakeTeams()),
        repository=RepositoryContextLoader(
            repository,
            ContextFileSelector(limits.max_files),
            ContextFileFetcher(repository, limits.max_bytes),
        ),
        analyzer=RepositoryAnalyzer(DependencyAnalyzer(), CommandAnalyzer()),
        limits=limits,
    )


def _request() -> ContextRequest:
    return ContextRequest(
        service_id=uuid.uuid4(),
        repository=RepositoryRef(uuid.uuid4(), "acme/payments-api", "main"),
        output_path="README.md",
        auth_header="Bearer test",
    )


@pytest.mark.asyncio
async def test_collect_derives_facts_and_scrubs_env_values() -> None:
    context = await _service().collect(_request())

    assert context.facts["name"] == "Payments API"
    # Manifests are read in EXACT_FILE_PRIORITY order: pyproject.toml wins the language;
    # dependencies are de-duplicated case-insensitively in that order.
    assert context.facts["language"] == "Python"
    assert context.facts["dependencies"] == ["fastapi", "React"]
    assert context.facts["env_keys"] == ["DATABASE_URL"]
    assert context.facts["install_command"] == "yarn install"
    assert context.facts["run_command"] == "make run"
    env_file = next(item for item in context.files if item["path"] == ".env.example")
    assert "secret" not in env_file["content"]
    # Target README.md is missing: readme.md is used for context, no base SHA for commit.
    assert context.existing_readme == "# Previous\n"
    assert context.base_content_sha is None
    assert any("readme.md" in note for note in context.sources["notes"])
    assert context.commits[0]["sha"] == "c" * 40


@pytest.mark.asyncio
async def test_catalog_outage_is_a_context_error() -> None:
    with pytest.raises(ContextError):
        await _service(FakeCatalog(fail=True)).collect(_request())


def test_dependency_analyzer_is_open_for_new_ecosystems() -> None:
    class MixParser(DependencyParser):
        language = "Elixir"

        def supports(self, filename: str) -> bool:
            return filename == "mix.exs"

        def parse(self, content: str) -> list[str]:
            return ["phoenix"]

    analyzer = DependencyAnalyzer([*DEFAULT_DEPENDENCY_PARSERS, MixParser()])
    deps, language = analyzer.analyze([FetchedFile(path="mix.exs", content="defp deps")])
    assert (deps, language) == (["phoenix"], "Elixir")
