"""Value-object validators for settings and generation requests."""


def validate_repo_full_name(value: str) -> str:
    parts = value.strip().split("/")
    if len(parts) != 2 or not all(parts):
        raise ValueError("repoFullName must be owner/repo")
    return value.strip()


def validate_branch(value: str) -> str:
    if (
        not value
        or any(ch.isspace() or ord(ch) < 32 for ch in value)
        or ".." in value
        or value.startswith("-")
    ):
        raise ValueError("invalid branch")
    return value


def validate_output_path(value: str) -> str:
    if (
        not value
        or value.startswith("/")
        or ".." in value
        or "\x00" in value
        or value.startswith(".git/")
        or not value.endswith(".md")
    ):
        raise ValueError("outputPath must be a relative .md path")
    return value


def validate_commit_marker(value: str) -> str:
    if len(value) < 3 or len(value) > 128 or any(ord(ch) < 32 for ch in value):
        raise ValueError("commitMarker must be 3..128 printable characters")
    return value
