"""Derived repository facts: language, dependencies, env names, commands, layout."""

from collections.abc import Sequence
from dataclasses import dataclass

from app.application.services.context.commands import Command, CommandAnalyzer
from app.application.services.context.dependencies import DependencyAnalyzer
from app.application.services.context.env_file import EnvExampleFile
from app.application.services.context.models import FetchedFile
from app.application.services.context.tree import RepositoryTree


@dataclass(frozen=True, slots=True)
class RepositoryFacts:
    dependencies: list[str]
    language: str | None
    env_keys: list[str]
    commands: list[Command]
    tree_summary: str

    @property
    def install_command(self) -> str:
        return CommandAnalyzer.first(self.commands, "install")

    @property
    def run_command(self) -> str:
        return CommandAnalyzer.first(self.commands, "run")


class RepositoryAnalyzer:
    def __init__(self, dependencies: DependencyAnalyzer, commands: CommandAnalyzer) -> None:
        self._dependencies = dependencies
        self._commands = commands

    def analyze(self, tree: RepositoryTree, files: Sequence[FetchedFile]) -> RepositoryFacts:
        dependencies, language = self._dependencies.analyze(files)
        return RepositoryFacts(
            dependencies=dependencies,
            language=language,
            env_keys=self._env_keys(files),
            commands=self._commands.analyze(
                {item.path: item.content for item in files}, tree.paths
            ),
            tree_summary=tree.summary(),
        )

    @staticmethod
    def _env_keys(files: Sequence[FetchedFile]) -> list[str]:
        for item in files:
            if EnvExampleFile.matches(item.path):
                return EnvExampleFile.keys(item.content)
        return []
