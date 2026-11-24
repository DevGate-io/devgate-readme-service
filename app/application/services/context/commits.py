"""Commit history normalised from push payloads or the integration API."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class CommitSummary:
    LIMIT = 20

    sha: str
    message: str
    author_name: Any = None
    committed_at: Any = None
    added: list[Any] = field(default_factory=list)
    modified: list[Any] = field(default_factory=list)
    removed: list[Any] = field(default_factory=list)

    @classmethod
    def from_payload(cls, item: dict[str, Any]) -> "CommitSummary":
        return cls(
            sha=str(item.get("sha") or item.get("id") or ""),
            message=str(item.get("message") or "").strip()[:500],
            author_name=item.get("authorName") or (item.get("author") or {}).get("name"),
            committed_at=item.get("committedAt") or item.get("timestamp"),
            added=item.get("added") or [],
            modified=item.get("modified") or [],
            removed=item.get("removed") or [],
        )

    @classmethod
    def many(cls, rows: Iterable[Any] | None) -> list["CommitSummary"]:
        result = [cls.from_payload(item) for item in rows or [] if isinstance(item, dict)]
        return result[: cls.LIMIT]

    def to_prompt(self) -> dict[str, Any]:
        return {
            "sha": self.sha,
            "message": self.message,
            "authorName": self.author_name,
            "committedAt": self.committed_at,
            "added": self.added,
            "modified": self.modified,
            "removed": self.removed,
        }

    def to_source(self) -> dict[str, Any]:
        return {"sha": self.sha, "message": self.message}
