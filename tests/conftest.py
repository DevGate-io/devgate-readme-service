import asyncio
import base64
import io
import json
import logging
import os
import time
from contextlib import asynccontextmanager

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("README_CREDENTIALS_KEY", base64.b64encode(b"x" * 32).decode())
os.environ.setdefault("JWT_SECRET_BASE64", base64.b64encode(b"test-secret").decode())

import uuid
from dataclasses import replace

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.application.ports import AuditEvent
from app.application.services.generation.aborts import StepSkipped
from app.config import get_settings
from app.container import Adapters, Container
from app.domain.models import Base
from app.domain.value_objects import LlmConfig
from app.infrastructure.observability import JsonFormatter
from app.infrastructure.persistence import Database
from app.infrastructure.security.jwt import AuthenticatedUser
from app.main import app
from app.presentation.api.dependencies import provide_container, require_auth

TEST_DB = "sqlite+aiosqlite:///:memory:"


class RecordingAuditPublisher:
    """Audit must never open a broker connection during tests."""

    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def publish(self, event: AuditEvent) -> None:
        self.events.append(event)


class RecordingTaskQueue:
    def __init__(self) -> None:
        self.published: list[uuid.UUID] = []

    async def enqueue_generation(self, generation_id: uuid.UUID) -> None:
        self.published.append(generation_id)


class RecordingJournal:
    """In-memory journal: the SQLite pool shares one connection between sessions."""

    def __init__(self) -> None:
        self.events: list[dict] = []

    async def record(
        self, generation_id, code, *, level="info", stage=None, message=None, details=None
    ) -> None:
        self.events.append(
            {
                "generation_id": generation_id,
                "code": code,
                "level": level,
                "stage": stage,
                "message": message,
                "details": details,
            }
        )

    @asynccontextmanager
    async def stage(self, generation_id, stage: str):
        await self.record(generation_id, "stage_started", stage=stage)
        started = time.perf_counter()
        try:
            yield
        except StepSkipped as exc:
            await self.record(
                generation_id,
                "stage_finished",
                stage=stage,
                details={
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                    "aborted": True,
                    "reason": exc.reason,
                },
            )
            raise
        except Exception as exc:
            await self.record(
                generation_id,
                "stage_failed",
                stage=stage,
                level="error",
                message=str(exc),
                details={
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                    "error_type": type(exc).__name__,
                },
            )
            raise
        else:
            await self.record(
                generation_id,
                "stage_finished",
                stage=stage,
                details={"duration_ms": round((time.perf_counter() - started) * 1000)},
            )


class StaticLlm:
    """Returns ``response`` for every chat call."""

    def __init__(self, response: str = "") -> None:
        self.response = response
        self.calls: list[str] = []

    async def chat(self, config: LlmConfig, system: str, user: str) -> str:
        self.calls.append(user)
        return self.response

    async def ping(self, config: LlmConfig) -> tuple[bool, str | None]:
        return True, None


@pytest_asyncio.fixture
async def engine():
    eng = create_async_engine(TEST_DB)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def audit() -> RecordingAuditPublisher:
    return RecordingAuditPublisher()


@pytest.fixture
def task_queue() -> RecordingTaskQueue:
    return RecordingTaskQueue()


@pytest.fixture
def llm() -> StaticLlm:
    return StaticLlm()


@pytest.fixture
def mock_http(monkeypatch):
    """Route every ``httpx.AsyncClient`` created by adapters/clients to ``handler``.

    Adapters and upstream clients build their own client per request, so the transport
    is injected by wrapping the class. Not for tests that use ``api_client``.
    """
    real_client = httpx.AsyncClient

    def install(handler) -> None:
        def factory(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(*args, **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", factory)

    return install


@pytest.fixture
def sleeps(monkeypatch) -> list[float]:
    """Records ``asyncio.sleep`` delays instead of waiting (retry back-off)."""
    delays: list[float] = []

    async def fake_sleep(delay: float, *_args, **_kwargs) -> None:
        delays.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return delays


@pytest.fixture
def make_container(engine, audit, task_queue, llm):
    """Container on the SQLite engine with broker/LLM adapters replaced by fakes."""

    def _make(**overrides) -> Container:
        cfg = get_settings()
        adapters = replace(
            Adapters.from_settings(cfg),
            database=Database(engine),
            audit=audit,
            task_queue=task_queue,
            llm=llm,
        )
        return Container(
            cfg,
            replace(adapters, **overrides) if overrides else adapters,
            journal=RecordingJournal(),
        )

    return _make


@pytest.fixture
def container(make_container) -> Container:
    return make_container()


@pytest_asyncio.fixture
async def api_client(container):
    app.dependency_overrides[provide_container] = lambda: container
    app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
        sub="admin@devgate.local", user_id="admin-id", role="ADMIN", token="test"
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def anonymous_client(container):
    """API client with the real auth chain: no ``require_auth`` override."""
    app.dependency_overrides[provide_container] = lambda: container

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()


@pytest.fixture
def json_logs():
    """Collect everything logged during a test as parsed JSON lines (``JsonFormatter``)."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    def lines() -> list[dict]:
        return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]

    yield lines

    root.removeHandler(handler)
    root.setLevel(previous_level)
