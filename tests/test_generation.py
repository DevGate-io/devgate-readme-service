import uuid

import pytest
from sqlalchemy import select

import app.application.services.generation_service as generation_module
from app.application.services.commit_service import CommitService
from app.application.services.context_service import CollectedContext, ContextService
from app.container import Container
from app.domain.models import GenerationDocument, ReadmeGeneration, ReadmeSettings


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
async def test_manual_generation_without_commit(engine, session_factory, monkeypatch):
    async def fake_collect(_self, **_kwargs):
        return CollectedContext(
            facts=_facts(),
            files=[{"path": "pyproject.toml", "content": "[project]\nname='x'\n"}],
            commits=[{"sha": "a" * 40, "message": "feat: initial"}],
            existing_readme=None,
            base_content_sha=None,
            sources={"files": [], "commits": [], "existingReadme": False, "notes": []},
        )

    async def fake_chat(_config, _system, _user):
        return _readme()

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(generation_module, "engine", engine)
    monkeypatch.setattr(generation_module, "SessionLocal", session_factory)
    monkeypatch.setattr(ContextService, "collect", fake_collect)
    monkeypatch.setattr(generation_module, "chat", fake_chat)
    monkeypatch.setattr(generation_module, "publish_audit", noop)

    service_id = uuid.uuid4()
    async with session_factory() as session:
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
        session.add(settings)
        await session.flush()
        generation = await Container().generation_service.create_generation(
            session,
            settings.id,
            trigger="manual",
            source_sha=None,
            trigger_ref="admin",
            created_by="admin",
            commit_requested=False,
        )
        await session.commit()
        generation_id = generation.id

    await Container().generation_service.run(generation_id)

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


@pytest.mark.asyncio
async def test_running_generation_is_superseded_by_newer(engine, session_factory, monkeypatch):
    async def fake_collect(_self, **_kwargs):
        return CollectedContext(
            facts=_facts(),
            files=[],
            commits=[],
            existing_readme=None,
            base_content_sha=None,
            sources={},
        )

    async def fake_chat(_config, _system, _user):
        return _readme()

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(generation_module, "engine", engine)
    monkeypatch.setattr(generation_module, "SessionLocal", session_factory)
    monkeypatch.setattr(ContextService, "collect", fake_collect)
    monkeypatch.setattr(generation_module, "chat", fake_chat)
    monkeypatch.setattr(generation_module, "publish_audit", noop)

    async with session_factory() as session:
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
        session.add(settings)
        await session.flush()
        older = await Container().generation_service.create_generation(
            session,
            settings.id,
            trigger="manual",
            source_sha=None,
            trigger_ref="admin",
            created_by="admin",
            commit_requested=False,
        )
        newer = await Container().generation_service.create_generation(
            session,
            settings.id,
            trigger="manual",
            source_sha=None,
            trigger_ref="admin",
            created_by="admin",
            commit_requested=False,
        )
        await session.commit()
        older_id = older.id
        newer_id = newer.id

    await Container().generation_service.run(older_id)

    async with session_factory() as session:
        old_row = await session.get(ReadmeGeneration, older_id)
        new_row = await session.get(ReadmeGeneration, newer_id)
        assert old_row is not None and new_row is not None
        assert old_row.execution.status == "skipped"
        assert old_row.commit.status == "skipped"
        assert old_row.execution.skip_reason == "superseded"
        assert old_row.review.status == "superseded"
        assert new_row.execution.status == "queued"


@pytest.mark.asyncio
async def test_generation_validation_failure(engine, session_factory, monkeypatch):
    async def fake_collect(_self, **_kwargs):
        return CollectedContext(
            facts=_facts(),
            files=[],
            commits=[],
            existing_readme=None,
            base_content_sha=None,
            sources={},
        )

    async def bad_chat(_config, _system, _user):
        return "too short"

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(generation_module, "engine", engine)
    monkeypatch.setattr(generation_module, "SessionLocal", session_factory)
    monkeypatch.setattr(ContextService, "collect", fake_collect)
    monkeypatch.setattr(generation_module, "chat", bad_chat)
    monkeypatch.setattr(generation_module, "publish_audit", noop)

    async with session_factory() as session:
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
        session.add(settings)
        await session.flush()
        generation = await Container().generation_service.create_generation(
            session,
            settings.id,
            trigger="manual",
            source_sha=None,
            trigger_ref="admin",
            created_by="admin",
            commit_requested=False,
        )
        await session.commit()
        generation_id = generation.id

    await Container().generation_service.run(generation_id)

    async with session_factory() as session:
        row = await session.get(ReadmeGeneration, generation_id)
        assert row is not None
        assert row.execution.status == "failed"
        assert row.execution.skip_reason == "validation_failed"


@pytest.mark.asyncio
async def test_new_generation_supersedes_pending_review(session_factory):
    service_id = uuid.uuid4()
    async with session_factory() as session:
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
        session.add(settings)
        await session.flush()
        first = await Container().generation_service.create_generation(
            session,
            settings.id,
            trigger="manual",
            source_sha=None,
            trigger_ref="admin",
            created_by="admin",
            commit_requested=False,
        )
        await session.refresh(first)
        first.document = GenerationDocument(content="# Old\n")
        first.execution.status = "succeeded"
        first.review.status = "pending"
        first.commit.status = "none"
        await session.flush()

        approved = await Container().generation_service.create_generation(
            session,
            settings.id,
            trigger="manual",
            source_sha=None,
            trigger_ref="admin",
            created_by="admin",
            commit_requested=False,
        )
        await session.refresh(approved)
        approved.document = GenerationDocument(content="# Approved but failed\n")
        approved.execution.status = "failed"
        approved.review.status = "approved"
        approved.commit.status = "failed"
        await session.commit()
        first_id = first.id
        approved_id = approved.id

        second = await Container().generation_service.create_generation(
            session,
            settings.id,
            trigger="manual",
            source_sha=None,
            trigger_ref="admin",
            created_by="admin",
            commit_requested=False,
        )
        await session.commit()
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
async def test_legacy_auto_commit_still_works_without_review(engine, session_factory, monkeypatch):
    async def fake_collect(_self, **_kwargs):
        return CollectedContext(
            facts=_facts(),
            files=[],
            commits=[],
            existing_readme=None,
            base_content_sha=None,
            sources={},
        )

    async def fake_chat(_config, _system, _user):
        return _readme()

    async def fake_commit(_self, session, generation, settings, **_kwargs):
        generation.execution.status = "succeeded"
        generation.commit.status = "committed"
        generation.commit.sha = "c" * 40
        generation.commit.url = "https://github.com/acme/payments-api/commit/ccc"
        return type("Result", (), {"outcome": "committed"})()

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(generation_module, "engine", engine)
    monkeypatch.setattr(generation_module, "SessionLocal", session_factory)
    monkeypatch.setattr(ContextService, "collect", fake_collect)
    monkeypatch.setattr(generation_module, "chat", fake_chat)
    monkeypatch.setattr(CommitService, "commit", fake_commit)
    monkeypatch.setattr(generation_module, "publish_audit", noop)

    async with session_factory() as session:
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
        session.add(settings)
        await session.flush()
        generation = await Container().generation_service.create_generation(
            session,
            settings.id,
            trigger="manual",
            source_sha=None,
            trigger_ref="admin",
            created_by="admin",
            commit_requested=True,
        )
        await session.commit()
        generation_id = generation.id

    await Container().generation_service.run(generation_id)

    async with session_factory() as session:
        row = await session.get(ReadmeGeneration, generation_id)
        assert row is not None
        assert row.execution.status == "succeeded"
        assert row.review.status == "none"
        assert row.commit.status == "committed"
        assert row.commit.sha == "c" * 40
