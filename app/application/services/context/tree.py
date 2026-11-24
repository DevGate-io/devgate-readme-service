"""Repository tree as reported by integration-service."""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class TreeEntry:
    path: str
    type: str
    size: int | None = None

    @property
    def is_file(self) -> bool:
        return self.type in ("blob", "file")

    @property
    def is_top_level(self) -> bool:
        return "/" not in self.path


class RepositoryTree:
    def __init__(self, entries: list[TreeEntry], *, truncated: bool = False) -> None:
        self._entries = entries
        self.truncated = truncated

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> "RepositoryTree":
        raw = payload.get("entries") or []
        entries: list[TreeEntry] = []
        if isinstance(raw, list):
            for item in raw:
                if not isinstance(item, dict):
                    continue
                path = str(item.get("path") or "").replace("\\", "/").strip("/")
                if not path:
                    continue
                entries.append(
                    TreeEntry(
                        path=path, type=str(item.get("type") or "blob"), size=item.get("size")
                    )
                )
        return cls(entries, truncated=bool(payload.get("truncated")))

    def __iter__(self) -> Iterator[TreeEntry]:
        return iter(self._entries)

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def files(self) -> list[TreeEntry]:
        return [entry for entry in self._entries if entry.is_file]

    @property
    def paths(self) -> set[str]:
        return {entry.path for entry in self._entries}

    def summary(self) -> str:
        top_dirs: dict[str, int] = {}
        top_files: list[str] = []
        for entry in self._entries:
            if not entry.is_top_level:
                top = entry.path.split("/", 1)[0]
                top_dirs[top] = top_dirs.get(top, 0) + 1
            elif entry.is_file:
                top_files.append(entry.path)

        lines = [f"Всего записей в дереве: {len(self._entries)}."]
        if top_dirs:
            lines.append("\n**Каталоги:**")
            for name, count in sorted(top_dirs.items(), key=lambda item: (-item[1], item[0]))[:12]:
                lines.append(f"- `{name}/` — {count}")
        if top_files:
            lines.append(
                "\n**Файлы в корне:** " + ", ".join(f"`{name}`" for name in sorted(top_files)[:20])
            )
        return "\n".join(lines)
