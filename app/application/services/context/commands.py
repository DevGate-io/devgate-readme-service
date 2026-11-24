"""Install/run/test command detection (one Strategy per build tool)."""

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Command:
    label: str
    command: str

    def to_dict(self) -> dict[str, str]:
        return {"label": self.label, "command": self.command}


class CommandDetector(ABC):
    @abstractmethod
    def detect(self, files: Mapping[str, str], tree_paths: set[str]) -> list[Command]:
        """``files`` maps fetched paths to content; ``tree_paths`` is the full tree."""


class MakefileDetector(CommandDetector):
    _TARGETS = (("install", "install"), ("run", "run"), ("dev", "dev"), ("test", "test"))

    def detect(self, files: Mapping[str, str], tree_paths: set[str]) -> list[Command]:
        if "Makefile" not in files:
            return []
        targets = re.findall(r"^([A-Za-z0-9_.-]+):", files["Makefile"], flags=re.MULTILINE)
        return [
            Command(label, f"make {target}")
            for label, target in self._TARGETS
            if target in targets
        ]


class NodeDetector(CommandDetector):
    _SCRIPTS = (("dev", "run"), ("start", "run"), ("test", "test"))

    def detect(self, files: Mapping[str, str], tree_paths: set[str]) -> list[Command]:
        if "package.json" not in files:
            return []
        manager = self._package_manager(tree_paths)
        commands = [Command("install", f"{manager} install")]
        try:
            scripts = json.loads(files["package.json"]).get("scripts") or {}
        except (ValueError, AttributeError):
            scripts = {}
        if isinstance(scripts, dict):
            for script, label in self._SCRIPTS:
                if script in scripts:
                    commands.append(Command(label, self._script_command(manager, script)))
        return commands

    @staticmethod
    def _package_manager(tree_paths: set[str]) -> str:
        if "pnpm-lock.yaml" in tree_paths:
            return "pnpm"
        if "yarn.lock" in tree_paths:
            return "yarn"
        return "npm"

    @staticmethod
    def _script_command(manager: str, script: str) -> str:
        if manager == "npm" and script not in {"start", "test"}:
            return f"npm run {script}"
        return f"{manager} {script}"


class PythonDetector(CommandDetector):
    def detect(self, files: Mapping[str, str], tree_paths: set[str]) -> list[Command]:
        if "pyproject.toml" in files:
            if "poetry.lock" in tree_paths:
                return [Command("install", "poetry install")]
            if "uv.lock" in tree_paths:
                return [Command("install", "uv sync")]
            if "requirements.txt" in files:
                return [Command("install", "pip install -r requirements.txt")]
            return [Command("install", "pip install -e .")]
        if "requirements.txt" in files:
            return [Command("install", "pip install -r requirements.txt")]
        return []


class _ManifestCommands(CommandDetector):
    """Fixed commands implied by the presence of a manifest."""

    def __init__(self, manifest: str, *commands: Command) -> None:
        self._manifest = manifest
        self._commands = list(commands)

    def detect(self, files: Mapping[str, str], tree_paths: set[str]) -> list[Command]:
        return list(self._commands) if self._manifest in files else []


DEFAULT_COMMAND_DETECTORS: tuple[CommandDetector, ...] = (
    MakefileDetector(),
    NodeDetector(),
    PythonDetector(),
    _ManifestCommands(
        "go.mod", Command("install", "go mod download"), Command("test", "go test ./...")
    ),
    _ManifestCommands(
        "Cargo.toml", Command("build", "cargo build"), Command("test", "cargo test")
    ),
    _ManifestCommands("build.gradle.kts", Command("build", "./gradlew build")),
    _ManifestCommands("pom.xml", Command("build", "mvn verify")),
)


class CommandAnalyzer:
    """Collects commands from all detectors in order, without duplicates."""

    def __init__(self, detectors: Sequence[CommandDetector] = DEFAULT_COMMAND_DETECTORS) -> None:
        self._detectors = tuple(detectors)

    def analyze(self, files: Mapping[str, str], tree_paths: set[str]) -> list[Command]:
        result: list[Command] = []
        for detector in self._detectors:
            for command in detector.detect(files, tree_paths):
                if command not in result:
                    result.append(command)
        return result

    @staticmethod
    def first(commands: Sequence[Command], label: str) -> str:
        return next((item.command for item in commands if item.label == label), "")
