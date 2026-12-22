"""Value objects of context collection."""

import uuid
from dataclasses import dataclass, field
from typing import Any

MAX_FILE_CHARS = 12_000


@dataclass(frozen=True, slots=True)
class ContextLimits:
    max_files: int = 40
    max_bytes: int = 262_144
    token_budget: int = 8_000

    @property
    def max_prompt_chars(self) -> int:
        """Rough chars-per-token estimate for the file section of the prompt."""
        return max(4_000, self.token_budget * 4)


@dataclass(frozen=True, slots=True)
class RepositoryRef:
    integration_id: uuid.UUID
    repo_full_name: str
    branch: str


@dataclass(frozen=True, slots=True)
class ContextRequest:
    service_id: uuid.UUID
    repository: RepositoryRef
    output_path: str
    auth_header: str
    push_commits: list[dict[str, Any]] | None = None


@dataclass(frozen=True, slots=True)
class FetchedFile:
    path: str
    content: str
    declared_bytes: int | None = None

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def size_bytes(self) -> int:
        return self.declared_bytes or len(self.content.encode("utf-8"))

    @property
    def truncated(self) -> bool:
        return len(self.content) >= MAX_FILE_CHARS

    def to_prompt(self) -> dict[str, Any]:
        return {"path": self.path, "content": self.content}

    def to_source(self) -> dict[str, Any]:
        return {"path": self.path, "bytes": self.size_bytes, "truncated": self.truncated}


@dataclass(slots=True)
class CollectedContext:
    """Facts and files handed to the template engine and the LLM prompt."""

    facts: dict[str, Any]
    files: list[dict[str, Any]]
    commits: list[dict[str, Any]]
    existing_readme: str | None
    base_content_sha: str | None
    sources: dict[str, Any] = field(default_factory=dict)

    @property
    def display_name(self) -> str | None:
        name = self.facts.get("name")
        return str(name) if name else None

    def to_prompt_payload(
        self,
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
            "facts": self.facts,
            "files": self.files,
            "commits": self.commits,
            "existingReadme": self.existing_readme,
        }
