import uuid

import pytest
from sqlalchemy import select

from app.application.services.commit import CommitService
from app.application.services.context import CollectedContext, ContextService
from app.application.services.generation import GenerationOrder
from app.domain.models import (
    GenerationDocument,
    PushEvent,
    PushEventTarget,
    ReadmeGeneration,
    ReadmeSettings,
)

INITIATOR = "a22d3910-8d75-4a80-a2ea-12c540735d54"
MANUAL = GenerationOrder.manual(INITIATOR)


def _facts() -> dict:
    return {
        "name": "Payments API",
        "description": "Internal payments service",
        "language": "Python",
        "tags": ["payments"],
        "dependencies": ["fastapi"],
        "env_keys": ["DATABASE_URL"],
        "tree_summary": "Всего записей: 2.",
        "install_command": "pip install -e .",
        "run_command": "make run",
        "docs_url": "",
        "repo_url": "https://github.com/acme/payments-api",
        "project_name": "Payments",
        "team_name": "Core",
    }


def _readme() -> str:
    return (
        "# Payments API\n\n"
        "Сервис обрабатывает платежи и предоставляет внутренний API для команд. "
        "Он хранит историю транзакций и публикует события. "
        * 4
        + "\n\n## О проекте\n\nPayments API — внутренний сервис.\n\n"
        + "## Возможности\n\n- Приём платежей\n- История операций\n\n"
        + "## Быстрый старт\n\n```bash\npip install -e .\nmake run\n```\n\n"
        + "## Конфигурация\n\n"
        + "| Переменная | Назначение |\n|---|---|\n| `DATABASE_URL` | База данных |\n\n"
        + "## Структура проекта\n\nВсего записей: 2.\n"
    )


@pytest.mark.asyncio
async def test_manual_generation_without_commit(
    container, session_factory, monkeypatch, llm, audit
):
    async def fake_collect(_self, _request):
        return CollectedContext(
            facts=_facts(),
            files=[{"path": "pyproject.toml", "content": "[project]\nname='x'\n"}],
            commits=[{"sha": "a" * 40, "message": "feat: initial"}],
            existing_readme=None,
            base_content_sha=None,
            sources={"files": [], "commits": [], "existingReadme": False, "notes": []},
        )

    llm.response = _readme()

    monkeypatch.setattr(ContextService, "collect", fake_collect)

    service_id = uuid.uuid4()
    async with container.uow_factory() as uow:
        settings = ReadmeSettings(
            service_id=service_id,
            integration_id=uuid.uuid4(),
            repo_full_name="acme/payments-api",
            branch="main",
            output_path="README.md",
            enabled=True,
            auto_commit=False,
            trigger_mode="manual",
            created_by="admin",
            updated_by="admin",
        )
        uow.settings.add(settings)
        await uow.flush()
        generation = await container.generation_factory.create(uow, settings.id, MANUAL)
        await uow.commit()
        generation_id = generation.id

    await container.generation_runner.run(generation_id)

    async with session_factory() as session:
        row = await session.get(ReadmeGeneration, generation_id)
        assert row is not None
        assert row.execution.status == "succeeded"
        assert row.commit.status == "none"
        assert row.review.status == "pending"
        document = row.document
        assert document is not None
        assert document.content and document.content.startswith("# Payments API")
        assert document.original_content == document.content
        assert "О проекте" in document.content
        assert row.sources and row.sources["llm"]["cached"] is False

        settings_row = await session.scalar(
            select(ReadmeSettings).where(ReadmeSettings.service_id == service_id)
        )
        assert settings_row is not None
        assert settings_row.last_generation_id == generation_id

    assert [event.action for event in audit.events] == [
        "readme.generated",
        "readme.review.requested",
        "readme.run.succeeded",
    ]
    _, _, notification = audit.events
    assert notification.notification_id == generation_id
    assert notification.actor_id == INITIATOR
    assert notification.target_id == service_id
    assert notification.target_label == "Payments API"

    generated = audit.events[0]
    assert generated.target_type == "service"
    assert generated.target_label == "Payments API"
    assert generated.payload["committed"] is False
    assert generated.payload["reviewStatus"] == "pending"


@pytest.mark.asyncio
async def test_running_generation_is_superseded_by_newer(
    container, session_factory, monkeypatch, llm, audit
):
    async def fake_collect(_self, _request):
        return CollectedContext(
            facts=_facts(),
            files=[],
            commits=[],
            existing_readme=None,
            base_content_sha=None,
            sources={},
        )

    llm.response = _readme()

    monkeypatch.setattr(ContextService, "collect", fake_collect)

    async with container.uow_factory() as uow:
        settings = ReadmeSettings(
            service_id=uuid.uuid4(),
            integration_id=uuid.uuid4(),
            repo_full_name="acme/payments-api",
            branch="main",
            output_path="README.md",
            enabled=True,
            auto_commit=False,
            trigger_mode="manual",
            created_by="admin",
            updated_by="admin",
        )
        uow.settings.add(settings)
        await uow.flush()
        older = await container.generation_factory.create(uow, settings.id, MANUAL)
        newer = await container.generation_factory.create(uow, settings.id, MANUAL)
        await uow.commit()
        older_id = older.id
        newer_id = newer.id

    await container.generation_runner.run(older_id)

    async with session_factory() as session:
        old_row = await session.get(ReadmeGeneration, older_id)
        new_row = await session.get(ReadmeGeneration, newer_id)
        assert old_row is not None and new_row is not None
        assert old_row.execution.status == "skipped"
        assert old_row.commit.status == "skipped"
        assert old_row.execution.skip_reason == "superseded"
        assert old_row.review.status == "superseded"
        assert new_row.execution.status == "queued"

    [notification] = audit.events
    assert notification.action == "readme.run.skipped"
    assert notification.notification_id == older_id
    assert notification.actor_id == INITIATOR


@pytest.mark.asyncio
async def test_generation_validation_failure(container, session_factory, monkeypatch, llm, audit):
    async def fake_collect(_self, _request):
        return CollectedContext(
            facts=_facts(),
            files=[],
            commits=[],
            existing_readme=None,
            base_content_sha=None,
            sources={},
        )

    llm.response = "too short"

    monkeypatch.setattr(ContextService, "collect", fake_collect)

    async with container.uow_factory() as uow:
        settings = ReadmeSettings(
            service_id=uuid.uuid4(),
            integration_id=uuid.uuid4(),
            repo_full_name="acme/payments-api",
            branch="main",
            output_path="README.md",
            enabled=True,
            auto_commit=False,
            trigger_mode="manual",
            created_by="admin",
            updated_by="admin",
        )
        uow.settings.add(settings)
        await uow.flush()
        generation = await container.generation_factory.create(uow, settings.id, MANUAL)
        await uow.commit()
        generation_id = generation.id

    await container.generation_runner.run(generation_id)

    async with session_factory() as session:
        row = await session.get(ReadmeGeneration, generation_id)
        assert row is not None
        assert row.execution.status == "failed"
        assert row.execution.skip_reason == "validation_failed"

    failed, notification = audit.events[-2:]
    assert failed.action == "readme.generation.failed"
    assert failed.payload["stage"] == "validation_failed"
    assert notification.action == "readme.run.failed"
    assert notification.notification_id == generation_id
    assert notification.actor_id == INITIATOR
    assert notification.payload == {}
    # The LLM was asked once and then once more to repair the invalid answer.
    assert len(llm.calls) == 2


@pytest.mark.asyncio
async def test_new_generation_supersedes_pending_review(container, session_factory):
    service_id = uuid.uuid4()
    async with container.uow_factory() as uow:
        settings = ReadmeSettings(
            service_id=service_id,
            integration_id=uuid.uuid4(),
            repo_full_name="acme/payments-api",
            branch="main",
            output_path="README.md",
            enabled=True,
            review_required=True,
            created_by="admin",
            updated_by="admin",
        )
        uow.settings.add(settings)
        await uow.flush()
        first = await container.generation_factory.create(uow, settings.id, MANUAL)
        await uow.refresh(first)
        first.document = GenerationDocument(content="# Old\n")
        first.execution.status = "succeeded"
        first.review.status = "pending"
        first.commit.status = "none"
        await uow.flush()

        approved = await container.generation_factory.create(uow, settings.id, MANUAL)
        await uow.refresh(approved)
        approved.document = GenerationDocument(content="# Approved but failed\n")
        approved.execution.status = "failed"
        approved.review.status = "approved"
        approved.commit.status = "failed"
        await uow.commit()
        first_id = first.id
        approved_id = approved.id

        second = await container.generation_factory.create(uow, settings.id, MANUAL)
        await uow.commit()
        second_id = second.id

    async with session_factory() as session:
        old = await session.get(ReadmeGeneration, first_id)
        approved = await session.get(ReadmeGeneration, approved_id)
        new = await session.get(ReadmeGeneration, second_id)
        assert old is not None and approved is not None and new is not None
        for stale in (old, approved):
            assert stale.execution.status == "skipped"
            assert stale.commit.status == "skipped"
            assert stale.execution.skip_reason == "superseded"
            assert stale.review.status == "superseded"
        assert new.review.status == "none"


@pytest.mark.asyncio
async def test_legacy_auto_commit_still_works_without_review(
    container, session_factory, monkeypatch, llm
):
    async def fake_collect(_self, _request):
        return CollectedContext(
            facts=_facts(),
            files=[],
            commits=[],
            existing_readme=None,
            base_content_sha=None,
            sources={},
        )

    llm.response = _readme()

    async def fake_commit(_self, uow, generation, settings, **_kwargs):
        generation.execution.status = "succeeded"
        generation.commit.status = "committed"
        generation.commit.sha = "c" * 40
        generation.commit.url = "https://github.com/acme/payments-api/commit/ccc"
        return type("Result", (), {"outcome": "committed"})()

    monkeypatch.setattr(ContextService, "collect", fake_collect)
    monkeypatch.setattr(CommitService, "commit", fake_commit)

    async with container.uow_factory() as uow:
        settings = ReadmeSettings(
            service_id=uuid.uuid4(),
            integration_id=uuid.uuid4(),
            repo_full_name="acme/payments-api",
            branch="main",
            output_path="README.md",
            enabled=True,
            review_required=False,
            auto_commit=True,
            trigger_mode="manual",
            created_by="admin",
            updated_by="admin",
        )
        uow.settings.add(settings)
        await uow.flush()
        generation = await container.generation_factory.create(
            uow, settings.id, GenerationOrder.manual("admin", commit=True)
        )
        await uow.commit()
        generation_id = generation.id

    await container.generation_runner.run(generation_id)

    async with session_factory() as session:
        row = await session.get(ReadmeGeneration, generation_id)
        assert row is not None
        assert row.execution.status == "succeeded"
        assert row.review.status == "none"
        assert row.commit.status == "committed"
        assert row.commit.sha == "c" * 40


@pytest.mark.asyncio
async def test_push_during_generation_schedules_follow_up(container, session_factory, task_queue):
    """A push observed while a generation ran must not be lost (latest_seen_sha)."""
    integration_id = uuid.uuid4()
    first_sha, newer_sha = "a" * 40, "b" * 40
    async with container.uow_factory() as uow:
        settings = ReadmeSettings(
            service_id=uuid.uuid4(),
            integration_id=integration_id,
            repo_full_name="acme/payments-api",
            branch="main",
            output_path="README.md",
            enabled=True,
            trigger_mode="every_push",
            cooldown_seconds=0,
            created_by="admin",
            updated_by="admin",
        )
        uow.settings.add(settings)
        for sha, delivery in ((first_sha, "delivery-a"), (newer_sha, "delivery-b")):
            uow.push_events.add(
                PushEvent(
                    delivery_id=delivery,
                    integration_id=integration_id,
                    repo_full_name="acme/payments-api",
                    ref="refs/heads/main",
                    branch="main",
                    after_sha=sha,
                    commits=[],
                )
            )
        await uow.flush()
        running = await container.generation_factory.create(
            uow,
            settings.id,
            GenerationOrder.push(
                source_sha=first_sha, trigger_ref="delivery-a", commit_requested=False
            ),
        )
        # The listener saw the newer push while the first generation was queued.
        settings.observe_push(newer_sha)
        await uow.commit()
        running_id, settings_id = running.id, settings.id

    await container.generation_runner.run(running_id)

    async with session_factory() as session:
        stale = await session.get(ReadmeGeneration, running_id)
        assert stale is not None
        assert stale.execution.status == "skipped"
        assert stale.execution.skip_reason == "superseded"

        followup = await session.scalar(
            select(ReadmeGeneration).where(ReadmeGeneration.id != running_id)
        )
        assert followup is not None
        assert followup.execution.source_sha == newer_sha
        assert followup.execution.trigger_ref == "delivery-b"
        assert followup.execution.status == "queued"
        assert followup.execution.task_published_at is not None

        target = await session.scalar(
            select(PushEventTarget).where(PushEventTarget.generation_id == followup.id)
        )
        assert target is not None
        assert (target.status, target.settings_id) == ("queued", settings_id)

    assert task_queue.published == [followup.id]
