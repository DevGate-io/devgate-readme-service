import uuid

import pytest

import app.application.services.commit_service as commit_module
from app.application.services.commit_service import CommitService
from app.application.services.generation_service import (
    GenerationError,
)
from app.container import Container
from app.domain.errors import UpstreamError
from app.domain.models import (
    GenerationCommit,
    GenerationDocument,
    GenerationExecution,
    GenerationLlmSnapshot,
    GenerationReview,
    ReadmeGeneration,
    ReadmeSettings,
)


def _generation(service_id: uuid.UUID, content: str, *, branch: str = "main"):
    return ReadmeGeneration(
        service_id=service_id,
        branch=branch,
        version=1,
        execution=GenerationExecution(status="running", trigger="manual"),
        commit=GenerationCommit(requested=True),
        document=GenerationDocument(content=content, base_content_sha="base-sha"),
        llm=GenerationLlmSnapshot(kind="ollama", model="test-model"),
        review=GenerationReview(),
        created_by="00000000-0000-0000-0000-000000000000",
    )


def _settings(service_id: uuid.UUID):
    return ReadmeSettings(
        service_id=service_id,
        integration_id=uuid.uuid4(),
        repo_full_name="acme/payments-api",
        branch="main",
        output_path="README.md",
        enabled=True,
        auto_commit=True,
        trigger_mode="every_push",
        created_by="admin",
        updated_by="admin",
    )


class FakeIntegrationClient:
    def __init__(self, current, commit_response=None, commit_error=None):
        self.current = current
        self.commit_response = commit_response
        self.commit_error = commit_error
        self.get_calls = []
        self.commit_calls = []

    async def get_file(self, *args, **kwargs):
        self.get_calls.append((args, kwargs))
        return self.current

    async def commit_file(self, *args, **kwargs):
        self.commit_calls.append((args, kwargs))
        if self.commit_error is not None:
            raise self.commit_error
        return self.commit_response


@pytest.mark.asyncio
async def test_no_changes_does_not_commit(session_factory, monkeypatch):
    content = "# Payments API\n\nBody\n"
    fake = FakeIntegrationClient(current={"content": content, "sha": "base-sha"})

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(commit_module, "publish_audit", noop)

    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, content)

    async with session_factory() as session:
        session.add_all([settings, generation])
        await session.flush()
        result = await CommitService(client=fake).commit(
            session,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await session.commit()

    assert result.outcome == "no_changes"
    assert fake.commit_calls == []
    assert generation.execution.status == "skipped"
    assert generation.commit.status == "skipped"
    assert generation.execution.skip_reason == "no_changes"


@pytest.mark.asyncio
async def test_commit_uses_generation_branch_and_expected_sha(session_factory, monkeypatch):
    content = "# Payments API\n\nBody\n"
    fake = FakeIntegrationClient(
        current={"content": "# Old\n", "sha": "base-sha"},
        commit_response={
            "commitSha": "c" * 40,
            "commitUrl": "https://github.com/acme/payments-api/commit/ccc",
        },
    )

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(commit_module, "publish_audit", noop)

    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, content, branch="release")

    async with session_factory() as session:
        session.add_all([settings, generation])
        await session.flush()
        result = await CommitService(client=fake).commit(
            session,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await session.commit()

    assert result.outcome == "committed"
    assert fake.get_calls[0][0][3] == "release"
    commit_kwargs = fake.commit_calls[0][1]
    assert commit_kwargs["branch"] == "release"
    assert commit_kwargs["expected_content_sha"] == "base-sha"
    assert "[devgate-readme]" in commit_kwargs["message"]
    assert f"[gen:{generation.id}]" in commit_kwargs["message"]
    assert generation.execution.status == "succeeded"
    assert generation.commit.status == "committed"
    assert generation.commit.sha == "c" * 40
    assert settings.last_commit_sha == "c" * 40


@pytest.mark.asyncio
async def test_content_conflict_marks_commit_failed(session_factory, monkeypatch):
    content = "# Payments API\n\nBody\n"
    fake = FakeIntegrationClient(
        current={"content": "# Old\n", "sha": "base-sha"},
        commit_error=UpstreamError("integration-service", 409, "content_conflict"),
    )

    async def noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(commit_module, "publish_audit", noop)

    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, content)

    async with session_factory() as session:
        session.add_all([settings, generation])
        await session.flush()
        result = await CommitService(client=fake).commit(
            session,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await session.commit()

    assert result.outcome == "failed"
    assert result.reason == "content_conflict"
    assert generation.execution.status == "failed"
    assert generation.commit.status == "failed"
    assert generation.execution.skip_reason == "content_conflict"


@pytest.mark.asyncio
async def test_commit_existing_requires_approved_review(session_factory):
    service_id = uuid.uuid4()
    settings = _settings(service_id)
    settings.review_required = True
    generation = _generation(service_id, "# Payments API\n\nBody\n")
    generation.execution.status = "succeeded"
    generation.review.status = "pending"

    async with session_factory() as session:
        session.add_all([settings, generation])
        await session.flush()
        with pytest.raises(GenerationError) as exc:
            await Container().generation_service.commit_existing_generation(
                session, generation, actor_id="admin"
            )
        assert exc.value.code == "review_required"


@pytest.mark.asyncio
async def test_generation_parts_are_persisted_in_child_tables(session_factory):
    service_id = uuid.uuid4()
    generation = _generation(service_id, "# Payments API\n\nBody\n")
    generation.execution.status = "succeeded"
    generation.review.status = "approved"
    generation.commit.status = "committed"
    generation.commit.sha = "c" * 40
    generation.document.diff = "--- README.md\n+++ README.md\n"

    async with session_factory() as session:
        session.add(generation)
        await session.commit()

    async with session_factory() as session:
        row = await session.get(ReadmeGeneration, generation.id)
        assert row is not None
        assert row.execution.status == "succeeded"
        assert row.review.status == "approved"
        assert row.commit.status == "committed"
        assert row.commit.sha == "c" * 40
        assert row.document is not None
        assert row.document.diff == "--- README.md\n+++ README.md\n"
        assert row.llm is not None
        assert row.llm.kind == "ollama"
