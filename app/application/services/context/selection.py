"""Which repository files are worth sending to the LLM."""

from app.application.services.context.tree import RepositoryTree

EXACT_FILE_PRIORITY = (
    "README.md",
    "README.MD",
    "readme.md",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "package.json",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle.kts",
    "settings.gradle.kts",
    "Makefile",
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yaml",
    ".env.example",
    ".env.sample",
    "openapi.yaml",
    "openapi.yml",
    "openapi.json",
    "swagger.yaml",
    "swagger.yml",
    "mkdocs.yml",
    "docs/README.md",
    "docs/index.md",
)

LOCKFILES = frozenset(
    {
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "poetry.lock",
        "uv.lock",
        "Cargo.lock",
        "go.sum",
    }
)

SOURCE_HINTS = frozenset(
    {
        "main.py",
        "app/main.py",
        "src/main.py",
        "src/index.ts",
        "src/index.js",
        "src/main.ts",
        "src/main.js",
        "cmd/main.go",
        "Main.java",
        "Application.java",
    }
)

_REQUIREMENTS = frozenset({"requirements.txt", "requirements-dev.txt"})
_GITLAB_CI = frozenset({".gitlab-ci.yml", ".gitlab-ci.yaml"})


class ContextFileSelector:
    """Manifests first (in priority order), then docs/CI/entrypoints, then top-level notes."""

    TOP_LEVEL_MARKDOWN_LIMIT = 5

    def __init__(self, max_files: int) -> None:
        self._max_files = max_files

    def select(self, tree: RepositoryTree) -> list[str]:
        files = tree.files
        paths = {entry.path for entry in files}
        selected = [
            exact
            for exact in EXACT_FILE_PRIORITY
            if exact in paths and exact.lower() != "readme.md"
        ]

        for entry in sorted(files, key=lambda item: (len(item.path), item.path)):
            path = entry.path
            if path in selected or path.lower().endswith("readme.md") or path in LOCKFILES:
                continue
            if self._is_hint(path):
                selected.append(path)

        top_markdown = [
            entry.path
            for entry in files
            if entry.is_top_level
            and entry.path.lower().endswith(".md")
            and not entry.path.lower().startswith("readme")
            and entry.path not in selected
        ]
        selected.extend(top_markdown[: self.TOP_LEVEL_MARKDOWN_LIMIT])
        return selected[: self._max_files]

    @staticmethod
    def _is_hint(path: str) -> bool:
        name = path.rsplit("/", 1)[-1]
        return (
            name in _REQUIREMENTS
            or (path.startswith("docs/") and path.endswith(".md"))
            or (path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml")))
            or path in _GITLAB_CI
            or name in SOURCE_HINTS
        )
