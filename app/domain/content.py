"""Markdown content policy: normalisation, validation, hashing and diffs."""

import difflib
import hashlib
import re
from dataclasses import dataclass

from app.domain.errors import ValidationError


@dataclass(frozen=True, slots=True)
class MarkdownLimits:
    """Length bounds enforced on generated and reviewed README content."""

    min_length: int = 200
    max_length: int = 50_000


DEFAULT_MARKDOWN_LIMITS = MarkdownLimits()

_SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)(api[_-]?key|secret|password)\s*[:=]\s*['\"]?[A-Za-z0-9_\-/+=]{24,}"),
]


def normalize_markdown(content: str) -> str:
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text + "\n"


def validate_markdown(
    content: str,
    required_sections: list[str],
    limits: MarkdownLimits = DEFAULT_MARKDOWN_LIMITS,
) -> str:
    text = normalize_markdown(content)

    if not text.startswith("# "):
        raise ValidationError("README must start with an H1 heading")
    if len(text) < limits.min_length:
        raise ValidationError(f"README is shorter than {limits.min_length} characters")
    if len(text) > limits.max_length:
        raise ValidationError(f"README is longer than {limits.max_length} characters")

    if "<!--AI:" in text:
        raise ValidationError("README still contains unresolved AI fill markers")
    if "{{" in text or "{%" in text:
        raise ValidationError("README contains unresolved template syntax")
    if text.lstrip().startswith("```"):
        raise ValidationError("README must not be wrapped in a Markdown code fence")

    lowered = text.lower()
    for forbidden in ("<script", "javascript:", "<iframe", " onerror=", " onload="):
        if forbidden in lowered:
            raise ValidationError(f"README contains unsafe HTML: {forbidden}")

    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            raise ValidationError("README appears to contain a secret or private key")

    missing = [section for section in required_sections if not _has_section(text, section)]
    if missing:
        raise ValidationError("README is missing sections: " + ", ".join(missing))

    return text


def validate_review_content(
    content: str,
    limits: MarkdownLimits = DEFAULT_MARKDOWN_LIMITS,
) -> str:
    """Validate a human-edited README without enforcing generated-template sections."""
    text = normalize_markdown(content)

    if not text.startswith("# "):
        raise ValidationError("README must start with an H1 heading")
    if len(text) > limits.max_length:
        raise ValidationError(f"README is longer than {limits.max_length} characters")

    if "<!--AI:" in text:
        raise ValidationError("README still contains unresolved AI fill markers")
    if "{{" in text or "{%" in text:
        raise ValidationError("README contains unresolved template syntax")
    if text.lstrip().startswith("```"):
        raise ValidationError("README must not be wrapped in a Markdown code fence")

    lowered = text.lower()
    for forbidden in ("<script", "javascript:", "<iframe", " onerror=", " onload="):
        if forbidden in lowered:
            raise ValidationError(f"README contains unsafe HTML: {forbidden}")

    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            raise ValidationError("README appears to contain a secret or private key")

    return text


def content_sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def make_diff(path: str, before: str | None, after: str) -> str:
    diff = difflib.unified_diff(
        (before or "").splitlines(),
        after.splitlines(),
        fromfile=f"a/{path}" if before is not None else "/dev/null",
        tofile=f"b/{path}",
        lineterm="",
    )
    text = "\n".join(diff)
    return text[:50_000]


def _has_section(text: str, section: str) -> bool:
    pattern = rf"(?im)^##+\s+[^\n]*{re.escape(section)}[^\n]*$"
    return re.search(pattern, text) is not None
