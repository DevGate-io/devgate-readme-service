"""Log context and stage timing shared by use cases (stdlib only).

Fields bound with :func:`log_context` are attached to every log record emitted while
the block runs (see ``infrastructure.observability.JsonFormatter``), so a worker log
line can be tied to ``generation_id``/``service_id``/``push_event_id`` without
threading them through every call. Never bind secrets, prompts or file contents.
"""

import logging
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType
from typing import Any

_NO_CONTEXT: Mapping[str, Any] = MappingProxyType({})
_context: ContextVar[Mapping[str, Any]] = ContextVar("log_context", default=_NO_CONTEXT)


def current_log_context() -> Mapping[str, Any]:
    return _context.get()


@contextmanager
def log_context(**fields: Any) -> Iterator[None]:
    """Bind ``fields`` (``None`` values are skipped) for the duration of the block."""
    bound = {key: str(value) for key, value in fields.items() if value is not None}
    token = _context.set({**_context.get(), **bound})
    try:
        yield
    finally:
        _context.reset(token)


@contextmanager
def log_stage(logger: logging.Logger, stage: str) -> Iterator[None]:
    """Log how long a pipeline ``stage`` took and whether it raised."""
    started = time.perf_counter()
    status = "ok"
    try:
        yield
    except BaseException as exc:
        status = "error"
        logger.info(
            "stage failed",
            extra={
                "stage": stage,
                "status": status,
                "error_type": type(exc).__name__,
                "duration_ms": _elapsed_ms(started),
            },
        )
        raise
    else:
        logger.info(
            "stage finished",
            extra={"stage": stage, "status": status, "duration_ms": _elapsed_ms(started)},
        )


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
