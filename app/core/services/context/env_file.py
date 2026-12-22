"""``.env.example``-style files: only variable names may reach the prompt."""

import re


class EnvExampleFile:
    SUFFIXES = (".env.example", ".env.sample")
    MAX_KEYS = 60
    _KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

    @classmethod
    def matches(cls, path: str) -> bool:
        return path.lower().endswith(cls.SUFFIXES)

    @staticmethod
    def sanitize(content: str) -> str:
        """Drop every value, keeping comments and layout."""
        lines: list[str] = []
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                lines.append(line)
                continue
            lines.append(f"{stripped.split('=', 1)[0].strip()}=")
        return "\n".join(lines)

    @classmethod
    def keys(cls, content: str) -> list[str]:
        keys: list[str] = []
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key = line.split("=", 1)[0].strip()
            if cls._KEY.fullmatch(key):
                keys.append(key)
        return keys[: cls.MAX_KEYS]
