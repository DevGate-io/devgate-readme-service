import base64
import os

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
from app.config import get_settings
from app.container import Adapters, Container
from app.domain.models import Base
from app.domain.value_objects import LlmConfig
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
        return Container(cfg, replace(adapters, **overrides) if overrides else adapters)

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
