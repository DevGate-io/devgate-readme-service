import asyncio
import json
import logging
import re

import pytest

from app.application.observability import current_log_context, log_context, log_stage
from app.infrastructure.observability import JsonFormatter, configure_logging
from app.infrastructure.observability.logging import redact


def _record(message: str = "hello", *, level: int = logging.INFO, **extra) -> logging.LogRecord:
    record = logging.LogRecord("app.test", level, __file__, 1, message, None, None)
    record.__dict__.update(extra)
    return record


def _format(record: logging.LogRecord) -> dict:
    return json.loads(JsonFormatter().format(record))


# ---- JsonFormatter --------------------------------------------------------------------


def test_formatter_emits_one_json_object_with_the_standard_fields() -> None:
    line = JsonFormatter().format(_record("generation started"))

    assert "\n" not in line
    entry = json.loads(line)
    assert entry["message"] == "generation started"
    assert entry["level"] == "INFO"
    assert entry["service"] == "devgate-readme-service"
    assert entry["logger"] == "app.test"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}\+00:00", entry["timestamp"])


def test_extra_fields_are_emitted_and_unserializable_values_are_stringified() -> None:
    import uuid

    generation_id = uuid.uuid4()

    entry = _format(
        _record(stage="context", duration_ms=12, status="ok", generation_id=generation_id)
    )

    assert entry["stage"] == "context"
    assert entry["duration_ms"] == 12
    assert entry["status"] == "ok"
    assert entry["generation_id"] == str(generation_id)


def test_non_ascii_messages_stay_readable() -> None:
    line = JsonFormatter().format(_record("README обновлён"))

    assert "README обновлён" in line


def test_exception_is_included_and_redacted() -> None:
    try:
        raise RuntimeError("boom Bearer abcdefghijklmnop123456")
    except RuntimeError:
        import sys

        record = _record("failed", level=logging.ERROR)
        record.exc_info = sys.exc_info()

    entry = _format(record)

    assert "RuntimeError" in entry["exception"]
    assert "abcdefghijklmnop123456" not in entry["exception"]


@pytest.mark.parametrize(
    ("raw", "secret"),
    [
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig", "eyJhbGciOiJIUzI1NiJ9"),
        ("token ghp_abcdefghijklmnopqrstuvwxyz0123456789", "ghp_abcdefghijklmnopqrstuvwxyz"),
        ("key sk-abcdefghijklmnopqrstuvwxyz", "sk-abcdefghijklmnopqrstuvwxyz"),
        ("github_pat_11ABCDEFG0abcdefghijklmnopqrstuvwxyz", "github_pat_11ABCDEFG0"),
        ('{"api_key": "supersecretvalue123"}', "supersecretvalue123"),
        ("password=hunter2hunter2", "hunter2hunter2"),
    ],
)
def test_credentials_never_reach_the_log_line(raw: str, secret: str) -> None:
    assert secret not in redact(raw)
    assert secret not in JsonFormatter().format(_record(raw))


def test_ordinary_text_is_not_touched_by_redaction() -> None:
    text = "generation finished: succeeded/pending in 1534 ms for acme/payments-api"

    assert redact(text) == text


# ---- log context ----------------------------------------------------------------------


def test_context_is_attached_to_every_record_and_restored() -> None:
    assert dict(current_log_context()) == {}

    with log_context(generation_id="g-1", service_id="s-1"):
        entry = _format(_record("inside"))
        with log_context(stage="x", branch=None):  # None values are skipped
            nested = _format(_record("nested"))

    after = _format(_record("after"))
    assert (entry["generation_id"], entry["service_id"]) == ("g-1", "s-1")
    assert nested["generation_id"] == "g-1" and nested["stage"] == "x" and "branch" not in nested
    assert "generation_id" not in after and "stage" not in after


def test_extra_overrides_the_bound_context() -> None:
    with log_context(status="running"):
        entry = _format(_record(status="ok"))

    assert entry["status"] == "ok"


@pytest.mark.asyncio
async def test_context_survives_awaits_and_is_isolated_between_tasks() -> None:
    seen: dict[str, str] = {}

    async def work(name: str, delay: float) -> None:
        with log_context(generation_id=name):
            await asyncio.sleep(delay)
            seen[name] = _format(_record("work"))["generation_id"]

    await asyncio.gather(work("g-a", 0.02), work("g-b", 0.01))

    assert seen == {"g-a": "g-a", "g-b": "g-b"}
    assert dict(current_log_context()) == {}


def test_context_is_restored_when_the_block_raises() -> None:
    with pytest.raises(ValueError), log_context(generation_id="g-1"):
        raise ValueError

    assert dict(current_log_context()) == {}


# ---- stages ---------------------------------------------------------------------------


def test_log_stage_reports_duration_and_status(json_logs) -> None:
    logger = logging.getLogger("app.test.stage")

    with log_stage(logger, "context"):
        pass

    [entry] = [e for e in json_logs() if e["logger"] == "app.test.stage"]
    assert entry["stage"] == "context"
    assert entry["status"] == "ok"
    assert isinstance(entry["duration_ms"], int) and entry["duration_ms"] >= 0


def test_log_stage_marks_failures_and_reraises(json_logs) -> None:
    logger = logging.getLogger("app.test.stage")

    with pytest.raises(KeyError), log_stage(logger, "compose"):
        raise KeyError("x")

    [entry] = [e for e in json_logs() if e["logger"] == "app.test.stage"]
    assert (entry["stage"], entry["status"], entry["error_type"]) == (
        "compose",
        "error",
        "KeyError",
    )


# ---- configure_logging ----------------------------------------------------------------


@pytest.fixture
def restore_root_logger():
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield root
    root.handlers[:] = handlers
    root.setLevel(level)


def _devgate_handlers(root: logging.Logger) -> list[logging.Handler]:
    return [h for h in root.handlers if getattr(h, "_devgate_handler", False)]


def test_configure_logging_is_idempotent(restore_root_logger) -> None:
    configure_logging("debug", "json")
    configure_logging("warning", "json")

    handlers = _devgate_handlers(restore_root_logger)
    assert len(handlers) == 1
    assert isinstance(handlers[0].formatter, JsonFormatter)
    assert restore_root_logger.level == logging.WARNING


def test_text_format_keeps_the_context(restore_root_logger) -> None:
    configure_logging("info", "text")
    [handler] = _devgate_handlers(restore_root_logger)

    with log_context(generation_id="g-1"):
        line = handler.format(_record("hello"))

    assert not isinstance(handler.formatter, JsonFormatter)
    assert "hello" in line and "generation_id=g-1" in line


def test_chatty_client_libraries_are_quietened(restore_root_logger) -> None:
    configure_logging("debug", "json")

    assert logging.getLogger("httpx").level == logging.WARNING
    assert logging.getLogger("httpcore").level == logging.WARNING
