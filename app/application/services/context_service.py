"""Collect catalog/repository context and build the LLM prompt payload."""

import asyncio
import json
import re
import tomllib
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.domain.errors import ContextError, UpstreamError
from app.infrastructure.clients import CatalogClient, IntegrationClient, UserClient

MAX_FILE_CHARS = 12_000
MAX_DEPENDENCIES = 30

EXACT_FILE_PRIORITY = [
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
]

LOCKFILES = {
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
    "go.sum",
}

SOURCE_HINTS = (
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
)

MANIFEST_NAMES = {
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "package.json",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle.kts",
    "Makefile",
}


@dataclass(slots=True)
class CollectedContext:
    facts: dict[str, Any]
    files: list[dict[str, Any]]
    commits: list[dict[str, Any]]
    existing_readme: str | None
    base_content_sha: str | None
    sources: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class _FetchedFile:
    path: str
    content: str
    declared_bytes: int | None


class ContextService:
    def __init__(
        self,
        catalog: CatalogClient,
        integration: IntegrationClient,
        users: UserClient,
    ) -> None:
        self._catalog = catalog
        self._integration = integration
        self._users = users

    async def collect(
        self,
        *,
        service_id: uuid.UUID,
        integration_id: uuid.UUID,
        repo_full_name: str,
        branch: str,
        output_path: str,
        auth_header: str,
        push_commits: list[dict[str, Any]] | None = None,
    ) -> CollectedContext:
        catalog = self._catalog
        integration = self._integration

        try:
            service = await catalog.get_service(service_id, auth_header)
        except UpstreamError as exc:
            raise ContextError(f"catalog service is unavailable: {exc.detail}") from exc

        project: dict[str, Any] = {}
        project_id = self._uuid_or_none(service.get("projectId"))
        if project_id:
            try:
                project = await catalog.get_project(project_id, auth_header)
            except UpstreamError:
                project = {}

        team: dict[str, Any] = {}
        team_id = self._uuid_or_none(service.get("ownerTeamId")) or self._uuid_or_none(
            project.get("teamId")
        )
        if team_id:
            try:
                team = await self._users.get_team(team_id, auth_header)
            except UpstreamError:
                team = {}

        try:
            tree_payload = await integration.get_tree(
                integration_id, repo_full_name, branch, auth_header
            )
        except UpstreamError as exc:
            raise ContextError(f"cannot read repository tree: {exc.detail}") from exc

        tree_entries = self._tree_entries(tree_payload)
        notes: list[str] = []
        if tree_payload.get("truncated"):
            notes.append("Дерево репозитория было усечено провайдером.")

        target_file: dict[str, Any] | None = None
        try:
            target_file = await integration.get_file(
                integration_id,
                repo_full_name,
                output_path,
                branch,
                auth_header,
                allow_not_found=True,
            )
        except UpstreamError as exc:
            notes.append(f"Не удалось прочитать целевой файл {output_path}: {exc.detail}")

        existing_readme = target_file.get("content") if isinstance(target_file, dict) else None
        base_content_sha = target_file.get("sha") if isinstance(target_file, dict) else None
        if not existing_readme:
            for candidate in ("README.md", "README.MD", "readme.md"):
                if candidate == output_path:
                    continue
                try:
                    readme_file = await integration.get_file(
                        integration_id,
                        repo_full_name,
                        candidate,
                        branch,
                        auth_header,
                        allow_not_found=True,
                    )
                except UpstreamError:
                    continue
                if isinstance(readme_file, dict) and readme_file.get("content"):
                    existing_readme = readme_file["content"]
                    notes.append(
                        f"Для контекста прочитан {candidate}; "
                        f"целевой файл {output_path} отсутствует."
                    )
                    break

        selected = self._select_paths(tree_entries)
        fetched, fetch_notes = await self._fetch_files(
            integration_id=integration_id,
            repo=repo_full_name,
            branch=branch,
            auth_header=auth_header,
            selected=selected,
        )
        notes.extend(fetch_notes)

        tree_paths = {entry["path"] for entry in tree_entries if entry.get("path")}
        env_keys = self._env_keys(fetched)
        dependencies, detected_language = self._dependencies(fetched)
        commands = self._commands(fetched, tree_paths)
        tree_summary = self._tree_summary(tree_entries)

        commits = self._commits(push_commits)
        if not commits:
            try:
                commits = self._commits(
                    await integration.list_commits(
                        integration_id, repo_full_name, branch, auth_header, per_page=20
                    )
                )
            except UpstreamError as exc:
                notes.append(f"Не удалось получить историю коммитов: {exc.detail}")

        language = (service.get("language") or detected_language or "").strip() or None
        facts: dict[str, Any] = {
            "name": service.get("name") or repo_full_name.split("/")[-1],
            "description": service.get("description") or "",
            "slug": service.get("slug") or "",
            "language": language,
            "tags": service.get("tags") or [],
            "dependencies": dependencies,
            "env_keys": env_keys,
            "tree_summary": tree_summary,
            "install_command": self._first_command(commands, "install"),
            "run_command": self._first_command(commands, "run"),
            "commands": commands,
            "repo_url": service.get("repoUrl") or "",
            "docs_url": service.get("docsUrl") or "",
            "project_name": project.get("name") or "",
            "project_description": project.get("description") or "",
            "team_name": team.get("name") or "",
            "team_slug": team.get("slug") or "",
            "branch": branch,
            "repo_full_name": repo_full_name,
            "environment_count": len(service.get("environments") or []),
            "health": service.get("health") or "unknown",
        }

        files = [{"path": item.path, "content": item.content} for item in fetched]
        files = self._apply_token_budget(files, notes)

        sources = {
            "files": [
                {
                    "path": item.path,
                    "bytes": item.declared_bytes or len(item.content.encode("utf-8")),
                    "truncated": len(item.content) >= MAX_FILE_CHARS,
                }
                for item in fetched
            ],
            "commits": [
                {"sha": item.get("sha"), "message": item.get("message")} for item in commits
            ],
            "existingReadme": bool(existing_readme),
            "notes": notes,
            "treeEntries": len(tree_entries),
        }

        return CollectedContext(
            facts=facts,
            files=files,
            commits=[self._commit_for_prompt(item) for item in commits],
            existing_readme=existing_readme,
            base_content_sha=base_content_sha,
            sources=sources,
        )

    @staticmethod
    def build_prompt_context(
        collected: CollectedContext,
        *,
        service_id: uuid.UUID,
        repo_full_name: str,
        branch: str,
        output_path: str,
        language: str,
    ) -> dict[str, Any]:
        return {
            "serviceId": str(service_id),
            "repoFullName": repo_full_name,
            "branch": branch,
            "outputPath": output_path,
            "language": language,
            "facts": collected.facts,
            "files": collected.files,
            "commits": collected.commits,
            "existingReadme": collected.existing_readme,
        }

    @staticmethod
    def _tree_entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
        raw = payload.get("entries") or []
        if not isinstance(raw, list):
            return []
        entries: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            path = str(item.get("path") or "").replace("\\", "/").strip("/")
            if not path:
                continue
            entries.append(
                {
                    "path": path,
                    "type": str(item.get("type") or "blob"),
                    "size": item.get("size"),
                }
            )
        return entries

    @staticmethod
    def _select_paths(entries: list[dict[str, Any]]) -> list[str]:
        settings = get_settings()
        blobs = [entry for entry in entries if entry["type"] in ("blob", "file")]
        paths = {entry["path"] for entry in blobs}
        selected: list[str] = []

        for exact in EXACT_FILE_PRIORITY:
            if exact in paths and exact.lower() != "readme.md":
                selected.append(exact)

        for entry in sorted(blobs, key=lambda item: (len(item["path"]), item["path"])):
            path = entry["path"]
            if path in selected or path.lower().endswith("readme.md") or path in LOCKFILES:
                continue
            name = path.rsplit("/", 1)[-1]
            if (
                name in {"requirements.txt", "requirements-dev.txt"}
                or path.startswith("docs/")
                and path.endswith(".md")
                or path.startswith(".github/workflows/")
                and path.endswith((".yml", ".yaml"))
                or path in {".gitlab-ci.yml", ".gitlab-ci.yaml"}
                or name in SOURCE_HINTS
            ):
                selected.append(path)

        # A few small top-level Markdown files often contain useful project notes.
        top_markdown = [
            entry["path"]
            for entry in blobs
            if "/" not in entry["path"]
            and entry["path"].lower().endswith(".md")
            and not entry["path"].lower().startswith("readme")
            and entry["path"] not in selected
        ]
        selected.extend(top_markdown[:5])

        return selected[: settings.readme_context_max_files]

    async def _fetch_files(
        self,
        *,
        integration_id: uuid.UUID,
        repo: str,
        branch: str,
        auth_header: str,
        selected: list[str],
    ) -> tuple[list[_FetchedFile], list[str]]:
        settings = get_settings()
        semaphore = asyncio.Semaphore(5)
        notes: list[str] = []
        total_bytes = 0

        async def fetch(path: str) -> tuple[_FetchedFile | None, str | None]:
            nonlocal total_bytes
            if total_bytes >= settings.readme_context_max_bytes:
                return None, f"Лимит контекста исчерпан, файл {path} не прочитан."
            async with semaphore:
                try:
                    payload = await self._integration.get_file(
                        integration_id, repo, path, branch, auth_header, allow_not_found=True
                    )
                except UpstreamError as exc:
                    return None, f"Файл {path} пропущен: {exc.detail}"

            if not isinstance(payload, dict) or not isinstance(payload.get("content"), str):
                return None, None

            content = payload["content"]
            if path.lower().endswith((".env.example", ".env.sample")):
                content = self._sanitize_env_file(content)
            if len(content) > MAX_FILE_CHARS:
                content = content[:MAX_FILE_CHARS] + "\n... (truncated)\n"
            total_bytes += len(content.encode("utf-8"))
            return (
                _FetchedFile(
                    path=path,
                    content=content,
                    declared_bytes=payload.get("size"),
                ),
                None,
            )

        results = await asyncio.gather(*(fetch(path) for path in selected))
        files: list[_FetchedFile] = []
        for item, note in results:
            if item is not None:
                files.append(item)
            if note:
                notes.append(note)
        return files, notes

    @staticmethod
    def _apply_token_budget(files: list[dict[str, Any]], notes: list[str]) -> list[dict[str, Any]]:
        settings = get_settings()
        max_chars = max(4_000, settings.readme_token_budget * 4)
        total = 0
        kept: list[dict[str, Any]] = []
        for item in files:
            size = len(item["content"])
            if total + size > max_chars:
                notes.append(f"Файл {item['path']} не включён в prompt из-за лимита токенов.")
                continue
            total += size
            kept.append(item)
        return kept

    @staticmethod
    def _env_keys(files: list[_FetchedFile]) -> list[str]:
        for item in files:
            if item.path.lower().endswith((".env.example", ".env.sample")):
                return ContextService._parse_env_keys(item.content)
        return []

    @staticmethod
    def _parse_env_keys(content: str) -> list[str]:
        keys: list[str] = []
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key = line.split("=", 1)[0].strip()
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                keys.append(key)
        return keys[:60]

    @staticmethod
    def _sanitize_env_file(content: str) -> str:
        lines: list[str] = []
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                lines.append(line)
                continue
            key = stripped.split("=", 1)[0].strip()
            lines.append(f"{key}=")
        return "\n".join(lines)

    @staticmethod
    def _dependencies(files: list[_FetchedFile]) -> tuple[list[str], str | None]:
        deps: list[str] = []
        language: str | None = None

        for item in files:
            name = item.path.rsplit("/", 1)[-1]
            if name == "package.json":
                language = language or "TypeScript/JavaScript"
                deps.extend(ContextService._parse_package_json(item.content))
            elif name == "pyproject.toml":
                language = language or "Python"
                deps.extend(ContextService._parse_pyproject(item.content))
            elif name.startswith("requirements") and name.endswith(".txt"):
                language = language or "Python"
                deps.extend(ContextService._parse_requirements(item.content))
            elif name == "go.mod":
                language = language or "Go"
                deps.extend(ContextService._parse_go_mod(item.content))
            elif name == "Cargo.toml":
                language = language or "Rust"
                deps.extend(ContextService._parse_cargo(item.content))
            elif name == "pom.xml":
                language = language or "Java"
                deps.extend(ContextService._parse_pom(item.content))
            elif name == "build.gradle.kts":
                language = language or "Kotlin"
                deps.extend(ContextService._parse_gradle(item.content))

        unique: list[str] = []
        seen: set[str] = set()
        for dep in deps:
            clean = dep.strip().strip("\"'")
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                unique.append(clean)
        return unique[:MAX_DEPENDENCIES], language

    @staticmethod
    def _parse_package_json(content: str) -> list[str]:
        try:
            data = json.loads(content)
        except ValueError:
            return []
        if not isinstance(data, dict):
            return []
        result: list[str] = []
        for section in ("dependencies", "devDependencies", "peerDependencies"):
            values = data.get(section)
            if isinstance(values, dict):
                result.extend(str(key) for key in values)
        return result

    @staticmethod
    def _parse_pyproject(content: str) -> list[str]:
        try:
            data = tomllib.loads(content)
        except (tomllib.TOMLDecodeError, ValueError):
            return []
        result: list[str] = []
        project = data.get("project")
        if isinstance(project, dict):
            values = project.get("dependencies")
            if isinstance(values, list):
                for dep in values:
                    if isinstance(dep, str):
                        result.append(ContextService._requirement_name(dep))
        tool = data.get("tool")
        if isinstance(tool, dict):
            poetry = tool.get("poetry")
            if isinstance(poetry, dict):
                for section in ("dependencies", "dev-dependencies"):
                    values = poetry.get(section)
                    if isinstance(values, dict):
                        result.extend(str(key) for key in values if key.lower() != "python")
        return result

    @staticmethod
    def _parse_requirements(content: str) -> list[str]:
        result: list[str] = []
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "-r", "-e", "--")):
                continue
            result.append(ContextService._requirement_name(line))
        return result

    @staticmethod
    def _requirement_name(value: str) -> str:
        return re.split(r"[<>=!~;\[\s]", value, maxsplit=1)[0].strip()

    @staticmethod
    def _parse_go_mod(content: str) -> list[str]:
        deps: list[str] = []
        in_block = False
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("require ("):
                in_block = True
                continue
            if in_block and stripped == ")":
                in_block = False
                continue
            if in_block and stripped:
                deps.append(stripped.split()[0])
            elif stripped.startswith("require "):
                parts = stripped.split()
                if len(parts) >= 2:
                    deps.append(parts[1])
        return deps

    @staticmethod
    def _parse_cargo(content: str) -> list[str]:
        try:
            data = tomllib.loads(content)
        except (tomllib.TOMLDecodeError, ValueError):
            return []
        result: list[str] = []
        deps = data.get("dependencies")
        if isinstance(deps, dict):
            result.extend(str(key) for key in deps)
        return result

    @staticmethod
    def _parse_pom(content: str) -> list[str]:
        return re.findall(r"<artifactId>([^<]+)</artifactId>", content)[:MAX_DEPENDENCIES]

    @staticmethod
    def _parse_gradle(content: str) -> list[str]:
        return re.findall(r"implementation\([\"']([^\"']+)[\"']\)", content)[:MAX_DEPENDENCIES]

    @staticmethod
    def _commands(files: list[_FetchedFile], tree_paths: set[str]) -> list[dict[str, str]]:
        commands: list[dict[str, str]] = []
        file_map = {item.path: item.content for item in files}

        if "Makefile" in file_map:
            targets = re.findall(r"^([A-Za-z0-9_.-]+):", file_map["Makefile"], flags=re.MULTILINE)
            for label, target in (
                ("install", "install"),
                ("run", "run"),
                ("dev", "dev"),
                ("test", "test"),
            ):
                if target in targets:
                    commands.append({"label": label, "command": f"make {target}"})

        if "package.json" in file_map:
            package_manager = "npm"
            if "pnpm-lock.yaml" in tree_paths:
                package_manager = "pnpm"
            elif "yarn.lock" in tree_paths:
                package_manager = "yarn"
            install = f"{package_manager} install" if package_manager != "npm" else "npm install"
            commands.append({"label": "install", "command": install})
            try:
                scripts = json.loads(file_map["package.json"]).get("scripts") or {}
            except (ValueError, AttributeError):
                scripts = {}
            if isinstance(scripts, dict):
                for script, label in (("dev", "run"), ("start", "run"), ("test", "test")):
                    if script in scripts:
                        command = (
                            f"npm run {script}"
                            if package_manager == "npm" and script not in {"start", "test"}
                            else f"{package_manager} {script}"
                        )
                        commands.append({"label": label, "command": command})

        if "pyproject.toml" in file_map:
            if "poetry.lock" in tree_paths:
                commands.append({"label": "install", "command": "poetry install"})
            elif "uv.lock" in tree_paths:
                commands.append({"label": "install", "command": "uv sync"})
            elif "requirements.txt" in file_map:
                commands.append({"label": "install", "command": "pip install -r requirements.txt"})
            else:
                commands.append({"label": "install", "command": "pip install -e ."})
        elif "requirements.txt" in file_map:
            commands.append({"label": "install", "command": "pip install -r requirements.txt"})

        if "go.mod" in file_map:
            commands.append({"label": "install", "command": "go mod download"})
            commands.append({"label": "test", "command": "go test ./..."})
        if "Cargo.toml" in file_map:
            commands.append({"label": "build", "command": "cargo build"})
            commands.append({"label": "test", "command": "cargo test"})
        if "build.gradle.kts" in file_map:
            commands.append({"label": "build", "command": "./gradlew build"})
        if "pom.xml" in file_map:
            commands.append({"label": "build", "command": "mvn verify"})

        deduped: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for item in commands:
            key = (item["label"], item["command"])
            if key not in seen:
                seen.add(key)
                deduped.append(item)
        return deduped

    @staticmethod
    def _first_command(commands: list[dict[str, str]], label: str) -> str:
        for item in commands:
            if item["label"] == label:
                return item["command"]
        return ""

    @staticmethod
    def _tree_summary(entries: list[dict[str, Any]]) -> str:
        total = len(entries)
        top_dirs: dict[str, int] = {}
        top_files: list[str] = []
        for entry in entries:
            path = entry["path"]
            if "/" in path:
                top = path.split("/", 1)[0]
                top_dirs[top] = top_dirs.get(top, 0) + 1
            elif entry["type"] in ("blob", "file"):
                top_files.append(path.split("/")[-1])

        lines = [f"Всего записей в дереве: {total}."]
        if top_dirs:
            lines.append("\n**Каталоги:**")
            for name, count in sorted(top_dirs.items(), key=lambda item: (-item[1], item[0]))[:12]:
                lines.append(f"- `{name}/` — {count}")
        if top_files:
            lines.append(
                "\n**Файлы в корне:** " + ", ".join(f"`{name}`" for name in sorted(top_files)[:20])
            )
        return "\n".join(lines)

    @staticmethod
    def _commits(rows: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in rows or []:
            if not isinstance(item, dict):
                continue
            result.append(
                {
                    "sha": str(item.get("sha") or item.get("id") or ""),
                    "message": str(item.get("message") or "").strip()[:500],
                    "authorName": item.get("authorName") or (item.get("author") or {}).get("name"),
                    "committedAt": item.get("committedAt") or item.get("timestamp"),
                    "added": item.get("added") or [],
                    "modified": item.get("modified") or [],
                    "removed": item.get("removed") or [],
                }
            )
        return result[:20]

    @staticmethod
    def _commit_for_prompt(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "sha": item.get("sha"),
            "message": item.get("message"),
            "authorName": item.get("authorName"),
            "committedAt": item.get("committedAt"),
            "added": item.get("added") or [],
            "modified": item.get("modified") or [],
            "removed": item.get("removed") or [],
        }

    @staticmethod
    def _uuid_or_none(value: Any) -> uuid.UUID | None:
        if not value:
            return None
        try:
            return uuid.UUID(str(value))
        except (ValueError, TypeError):
            return None
