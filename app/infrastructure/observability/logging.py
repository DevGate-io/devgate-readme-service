"""Structured JSON logs: one object per line, ready for Loki/promtail."""

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from app.application.observability import current_log_context

SERVICE_NAME = "devgate-readme-service"

_REDACTIONS = (
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 ****"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"), "****"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "****"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "****"),
    (
        re.compile(r"(?i)(api[_-]?key|secret|password|token)(\"?\s*[:=]\s*\"?)[^\s\",;]{6,}"),
        r"\1\2****",
    ),
)

# Attributes every LogRecord has; anything else came from ``extra=`` and is emitted as a field.
_RECORD_ATTRIBUTES = frozenset(
    set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime", "taskName"}
)

_NOISY_LOGGERS = ("httpx", "httpcore", "aiormq", "aio_pika", "asyncio")


def redact(text: str) -> str:
    """Last line of defence against credentials ending up in a log line."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str = SERVICE_NAME) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "service": self._service,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        entry.update(current_log_context())
        for key, value in record.__dict__.items():
            if key not in _RECORD_ATTRIBUTES and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False, default=str)


class _ContextFormatter(logging.Formatter):
    """Human-readable fallback (``LOG_FORMAT=text``) that still shows the bound context."""

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        context = " ".join(f"{key}={value}" for key, value in current_log_context().items())
        return redact(f"{line} [{context}]" if context else line)


def configure_logging(level: str = "INFO", fmt: str = "json") -> None:
    """Replace the root handlers with a single stderr handler (idempotent)."""
    handler = logging.StreamHandler(sys.stderr)
    if fmt.lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(_ContextFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))

    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_devgate_handler", False):
            root.removeHandler(existing)
    handler._devgate_handler = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level.upper())

    # Per-request/-frame chatter from client libraries drowns out the application's own lines.
    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(max(root.level, logging.WARNING))
