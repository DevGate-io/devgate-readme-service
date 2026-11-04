import base64
import os

os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("README_CREDENTIALS_KEY", base64.b64encode(b"x" * 32).decode())
os.environ.setdefault("JWT_SECRET_BASE64", base64.b64encode(b"test-secret").decode())

import httpx
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.application.services import (
    commit_service,
    generation_service,
    review_service,
    settings_service,
    template_service,
)
from app.domain.models import Base
from app.infrastructure.persistence.database import get_session
from app.infrastructure.security.jwt import AuthenticatedUser
from app.main import app
from app.presentation.api.dependencies import require_auth

TEST_DB = "sqlite+aiosqlite:///:memory:"

_AUDIT_MODULES = (
    commit_service,
    generation_service,
    review_service,
    settings_service,
    template_service,
)


@pytest.fixture(autouse=True)
def no_audit(monkeypatch):
    """Audit publishing must never open a broker connection during tests."""

    async def _noop(*_args, **_kwargs):
        return None

    for module in _AUDIT_MODULES:
        monkeypatch.setattr(module, "publish_audit", _noop)
    return _noop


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


@pytest_asyncio.fixture
async def api_client(monkeypatch, session_factory):
    async def _session():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
        sub="admin@devgate.local", user_id="admin-id", role="ADMIN", token="test"
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    app.dependency_overrides.clear()
