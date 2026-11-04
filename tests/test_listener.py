import uuid

import pytest
from sqlalchemy import select

import app.application.services.push_service as listener_module
from app.application.dto.scm import (
    PushActor,
    PushCommit,
    PushRepository,
    ScmPushMessage,
)
from app.application.services.generation_service import GenerationService
from app.container import Container
from app.domain.models import PushEvent, PushEventTarget, ReadmeGeneration, ReadmeSettings


def _payload(
    *,
    after: str = "a" * 40,
    delivery_id: str = "delivery-1",
    branch: str = "main",
    message: str = "feat: add payments",
    pusher: PushActor | None = None,
) -> ScmPushMessage:
    return ScmPushMessage(
        event_id=delivery_id,
        delivery_id=delivery_id,
        provider="github",
        integration_id=uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"),
        repository=PushRepository(
            full_name="acme/payments-api",
            html_url="https://github.com/acme/payments-api",
            default_branch="main",
        ),
        ref=f"refs/heads/{branch}",
        branch=branch,
        before="0" * 40,
        after=after,
        pusher=pusher,
        commits=[
            PushCommit(
                id=after,
                message=message,
                added=["README.md"],
                modified=["src/app.py"],
            )
        ],
        head_commit=PushCommit(id=after, message=message),
    )


async def _settings(session_factory, **overrides):
    values = {
        "service_id": uuid.uuid4(),
        "integration_id": uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"),
        "repo_full_name": "acme/payments-api",
        "branch": "main",
        "output_path": "README.md",
        "enabled": True,
        "auto_commit": True,
        "trigger_mode": "every_push",
        "created_by": "admin",
        "updated_by": "admin",
    }
    values.update(overrides)
    async with session_factory() as session:
        settings = ReadmeSettings(**values)
        session.add(settings)
        await session.commit()
        return settings.id


@pytest.mark.asyncio
async def test_push_creates_generation_and_dispatches(engine, session_factory, monkeypatch):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID) -> None:
        published.append(generation_id)

    monkeypatch.setattr(listener_module, "SessionLocal", session_factory)
    monkeypatch.setattr(GenerationService, "dispatch", fake_dispatch)

    settings_id = await _settings(session_factory)
    payload = _payload()

    await Container().push_service.process(payload)

    assert len(published) == 1
    async with session_factory() as session:
        event = await session.scalar(select(PushEvent))
        assert event is not None
        assert event.delivery_id == "delivery-1"
        target = await session.scalar(select(PushEventTarget))
        assert target is not None
        assert target.settings_id == settings_id
        assert target.status == "queued"
        generation = await session.scalar(select(ReadmeGeneration))
        assert generation is not None
        assert generation.id == published[0]
        assert generation.execution.source_sha == "a" * 40
        settings = await session.get(ReadmeSettings, settings_id)
        assert settings is not None
        assert settings.latest_seen_sha == "a" * 40


@pytest.mark.asyncio
async def test_bot_marker_skips_generation(engine, session_factory, monkeypatch):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID) -> None:
        published.append(generation_id)

    monkeypatch.setattr(listener_module, "SessionLocal", session_factory)
    monkeypatch.setattr(GenerationService, "dispatch", fake_dispatch)

    settings_id = await _settings(session_factory)
    await Container().push_service.process(
        _payload(message="docs(readme): update README [devgate-readme] [gen:123]")
    )

    assert published == []
    async with session_factory() as session:
        target = await session.scalar(select(PushEventTarget))
        assert target is not None
        assert target.status == "skipped"
        assert target.reason == "bot_commit"
        assert await session.scalar(select(ReadmeGeneration)) is None
        settings = await session.get(ReadmeSettings, settings_id)
        assert settings is not None
        assert settings.latest_seen_sha is None


@pytest.mark.asyncio
async def test_other_branch_is_skipped(engine, session_factory, monkeypatch):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID) -> None:
        published.append(generation_id)

    monkeypatch.setattr(listener_module, "SessionLocal", session_factory)
    monkeypatch.setattr(GenerationService, "dispatch", fake_dispatch)

    await _settings(session_factory)
    await Container().push_service.process(_payload(branch="release"))

    assert published == []
    async with session_factory() as session:
        target = await session.scalar(select(PushEventTarget))
        assert target is not None
        assert target.status == "skipped"
        assert target.reason == "other_branch"


@pytest.mark.asyncio
async def test_disabled_settings_are_skipped(engine, session_factory, monkeypatch):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID) -> None:
        published.append(generation_id)

    monkeypatch.setattr(listener_module, "SessionLocal", session_factory)
    monkeypatch.setattr(GenerationService, "dispatch", fake_dispatch)

    await _settings(session_factory, enabled=False)
    await Container().push_service.process(_payload())

    assert published == []
    async with session_factory() as session:
        target = await session.scalar(select(PushEventTarget))
        assert target is not None
        assert target.status == "skipped"
        assert target.reason == "disabled"


@pytest.mark.asyncio
async def test_duplicate_delivery_republishes_unpublished_task(
    engine, session_factory, monkeypatch
):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID) -> None:
        published.append(generation_id)

    monkeypatch.setattr(listener_module, "SessionLocal", session_factory)
    monkeypatch.setattr(GenerationService, "dispatch", fake_dispatch)

    await _settings(session_factory)
    payload = _payload()

    await Container().push_service.process(payload)
    await Container().push_service.process(payload)

    assert len(published) == 2
    assert published[0] == published[1]
    async with session_factory() as session:
        assert len((await session.scalars(select(PushEvent))).all()) == 1
        assert len((await session.scalars(select(ReadmeGeneration))).all()) == 1
