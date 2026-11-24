"""Dependency extraction from build manifests (one Strategy per ecosystem)."""

import json
import re
import tomllib
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import ClassVar

from app.application.services.context.models import FetchedFile

MAX_DEPENDENCIES = 30


class DependencyParser(ABC):
    """Parses one manifest kind and reports the ecosystem's language."""

    language: ClassVar[str]

    @abstractmethod
    def supports(self, filename: str) -> bool: ...

    @abstractmethod
    def parse(self, content: str) -> list[str]: ...


class _ManifestParser(DependencyParser, ABC):
    filename: ClassVar[str]

    def supports(self, filename: str) -> bool:
        return filename == self.filename


def requirement_name(value: str) -> str:
    """``fastapi>=0.1 ; python_version>'3'`` → ``fastapi``."""
    return re.split(r"[<>=!~;\[\s]", value, maxsplit=1)[0].strip()


class PackageJsonParser(_ManifestParser):
    filename = "package.json"
    language = "TypeScript/JavaScript"

    def parse(self, content: str) -> list[str]:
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


class PyprojectParser(_ManifestParser):
    filename = "pyproject.toml"
    language = "Python"

    def parse(self, content: str) -> list[str]:
        try:
            data = tomllib.loads(content)
        except (tomllib.TOMLDecodeError, ValueError):
            return []
        result: list[str] = []
        project = data.get("project")
        if isinstance(project, dict):
            values = project.get("dependencies")
            if isinstance(values, list):
                result.extend(requirement_name(dep) for dep in values if isinstance(dep, str))
        tool = data.get("tool")
        if isinstance(tool, dict):
            poetry = tool.get("poetry")
            if isinstance(poetry, dict):
                for section in ("dependencies", "dev-dependencies"):
                    values = poetry.get(section)
                    if isinstance(values, dict):
                        result.extend(str(key) for key in values if key.lower() != "python")
        return result


class RequirementsParser(DependencyParser):
    language = "Python"

    def supports(self, filename: str) -> bool:
        return filename.startswith("requirements") and filename.endswith(".txt")

    def parse(self, content: str) -> list[str]:
        result: list[str] = []
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "-r", "-e", "--")):
                continue
            result.append(requirement_name(line))
        return result


class GoModParser(_ManifestParser):
    filename = "go.mod"
    language = "Go"

    def parse(self, content: str) -> list[str]:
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


class CargoParser(_ManifestParser):
    filename = "Cargo.toml"
    language = "Rust"

    def parse(self, content: str) -> list[str]:
        try:
            data = tomllib.loads(content)
        except (tomllib.TOMLDecodeError, ValueError):
            return []
        deps = data.get("dependencies")
        return [str(key) for key in deps] if isinstance(deps, dict) else []


class PomParser(_ManifestParser):
    filename = "pom.xml"
    language = "Java"

    def parse(self, content: str) -> list[str]:
        return re.findall(r"<artifactId>([^<]+)</artifactId>", content)[:MAX_DEPENDENCIES]


class GradleKtsParser(_ManifestParser):
    filename = "build.gradle.kts"
    language = "Kotlin"

    def parse(self, content: str) -> list[str]:
        return re.findall(r"implementation\([\"']([^\"']+)[\"']\)", content)[:MAX_DEPENDENCIES]


DEFAULT_DEPENDENCY_PARSERS: tuple[DependencyParser, ...] = (
    PackageJsonParser(),
    PyprojectParser(),
    RequirementsParser(),
    GoModParser(),
    CargoParser(),
    PomParser(),
    GradleKtsParser(),
)


class DependencyAnalyzer:
    """Runs the first matching parser per file; the first detected language wins."""

    def __init__(self, parsers: Sequence[DependencyParser] = DEFAULT_DEPENDENCY_PARSERS) -> None:
        self._parsers = tuple(parsers)

    def analyze(self, files: Sequence[FetchedFile]) -> tuple[list[str], str | None]:
        deps: list[str] = []
        language: str | None = None
        for item in files:
            parser = self._parser_for(item.name)
            if parser is None:
                continue
            language = language or parser.language
            deps.extend(parser.parse(item.content))
        return self._unique(deps)[:MAX_DEPENDENCIES], language

    def _parser_for(self, filename: str) -> DependencyParser | None:
        return next((parser for parser in self._parsers if parser.supports(filename)), None)

    @staticmethod
    def _unique(deps: list[str]) -> list[str]:
        unique: list[str] = []
        seen: set[str] = set()
        for dep in deps:
            clean = dep.strip().strip("\"'")
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                unique.append(clean)
        return unique
