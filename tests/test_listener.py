import uuid

import pytest
from sqlalchemy import select

from app.application.dto.scm import (
    PushActor,
    PushCommit,
    PushRepository,
    ScmPushMessage,
)
from app.application.services.generation import GenerationDispatcher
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
async def test_push_creates_generation_and_dispatches(container, session_factory, monkeypatch):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID, **_kwargs) -> None:
        published.append(generation_id)

    monkeypatch.setattr(GenerationDispatcher, "dispatch", fake_dispatch)

    settings_id = await _settings(session_factory)
    payload = _payload()

    await container.push_service.process(payload)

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
async def test_bot_marker_skips_generation(container, session_factory, monkeypatch):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID, **_kwargs) -> None:
        published.append(generation_id)

    monkeypatch.setattr(GenerationDispatcher, "dispatch", fake_dispatch)

    settings_id = await _settings(session_factory)
    await container.push_service.process(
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
async def test_other_branch_is_skipped(container, session_factory, monkeypatch):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID, **_kwargs) -> None:
        published.append(generation_id)

    monkeypatch.setattr(GenerationDispatcher, "dispatch", fake_dispatch)

    await _settings(session_factory)
    await container.push_service.process(_payload(branch="release"))

    assert published == []
    async with session_factory() as session:
        target = await session.scalar(select(PushEventTarget))
        assert target is not None
        assert target.status == "skipped"
        assert target.reason == "other_branch"


@pytest.mark.asyncio
async def test_disabled_settings_are_skipped(container, session_factory, monkeypatch):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID, **_kwargs) -> None:
        published.append(generation_id)

    monkeypatch.setattr(GenerationDispatcher, "dispatch", fake_dispatch)

    await _settings(session_factory, enabled=False)
    await container.push_service.process(_payload())

    assert published == []
    async with session_factory() as session:
        target = await session.scalar(select(PushEventTarget))
        assert target is not None
        assert target.status == "skipped"
        assert target.reason == "disabled"


@pytest.mark.asyncio
async def test_duplicate_delivery_republishes_unpublished_task(
    container, session_factory, monkeypatch
):
    published: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID, **_kwargs) -> None:
        published.append(generation_id)

    monkeypatch.setattr(GenerationDispatcher, "dispatch", fake_dispatch)

    await _settings(session_factory)
    payload = _payload()

    await container.push_service.process(payload)
    await container.push_service.process(payload)

    assert len(published) == 2
    assert published[0] == published[1]
    async with session_factory() as session:
        assert len((await session.scalars(select(PushEvent))).all()) == 1
        assert len((await session.scalars(select(ReadmeGeneration))).all()) == 1


async def _finish_generation(session_factory, generation_id: uuid.UUID, status: str = "succeeded"):
    async with session_factory() as session:
        generation = await session.get(ReadmeGeneration, generation_id)
        assert generation is not None
        generation.execution.status = status
        await session.commit()


@pytest.fixture
def published(monkeypatch) -> list[uuid.UUID]:
    ids: list[uuid.UUID] = []

    async def fake_dispatch(_self, generation_id: uuid.UUID, **_kwargs) -> None:
        ids.append(generation_id)

    monkeypatch.setattr(GenerationDispatcher, "dispatch", fake_dispatch)
    return ids


@pytest.mark.asyncio
async def test_push_within_cooldown_is_skipped_without_moving_latest_seen_sha(
    container, session_factory, published
):
    settings_id = await _settings(session_factory, cooldown_seconds=120)

    await container.push_service.process(_payload(after="a" * 40, delivery_id="delivery-1"))
    await _finish_generation(session_factory, published[0])
    await container.push_service.process(_payload(after="b" * 40, delivery_id="delivery-2"))

    assert len(published) == 1
    async with session_factory() as session:
        targets = (await session.scalars(select(PushEventTarget))).all()
        assert sorted(t.status for t in targets) == ["queued", "skipped"]
        skipped = next(t for t in targets if t.status == "skipped")
        assert skipped.reason == "cooldown"
        assert len((await session.scalars(select(ReadmeGeneration))).all()) == 1
        settings = await session.get(ReadmeSettings, settings_id)
        assert settings is not None
        # a cooled-down push is not a follow-up candidate: only the first sha was observed
        assert settings.latest_seen_sha == "a" * 40


@pytest.mark.asyncio
async def test_zero_cooldown_allows_back_to_back_generations(
    container, session_factory, published
):
    await _settings(session_factory, cooldown_seconds=0)

    await container.push_service.process(_payload(after="a" * 40, delivery_id="delivery-1"))
    await _finish_generation(session_factory, published[0])
    await container.push_service.process(_payload(after="b" * 40, delivery_id="delivery-2"))

    assert len(published) == 2
    assert published[0] != published[1]
    async with session_factory() as session:
        versions = sorted((await session.scalars(select(ReadmeGeneration.version))).all())
        assert versions == [1, 2]


@pytest.mark.asyncio
async def test_cooldown_counts_generations_of_any_trigger(container, session_factory, published):
    from app.application.services.generation import GenerationOrder

    settings_id = await _settings(session_factory, cooldown_seconds=120)
    async with container.uow_factory() as uow:
        manual = await container.generation_factory.create(
            uow, settings_id, GenerationOrder.manual("admin")
        )
        await uow.commit()
        manual_id = manual.id
    await _finish_generation(session_factory, manual_id)

    await container.push_service.process(_payload())

    assert published == []
    async with session_factory() as session:
        target = await session.scalar(select(PushEventTarget))
        assert target is not None
        assert (target.status, target.reason) == ("skipped", "cooldown")


@pytest.mark.asyncio
async def test_push_during_running_generation_is_coalesced(container, session_factory, published):
    settings_id = await _settings(session_factory, cooldown_seconds=0)

    await container.push_service.process(_payload(after="a" * 40, delivery_id="delivery-1"))
    # generation 1 is still queued/running -> the second push must not start another one
    await container.push_service.process(_payload(after="b" * 40, delivery_id="delivery-2"))

    assert len(published) == 1
    async with session_factory() as session:
        targets = (await session.scalars(select(PushEventTarget))).all()
        skipped = next(t for t in targets if t.status == "skipped")
        assert skipped.reason == "generation_in_progress"
        settings = await session.get(ReadmeSettings, settings_id)
        assert settings is not None
        # ...but it is remembered so the follow-up can pick it up
        assert settings.latest_seen_sha == "b" * 40
