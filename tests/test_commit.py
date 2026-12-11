import uuid

import pytest

from app.application.services.audit_trail import AuditTrail
from app.application.services.commit import CommitAuthor, CommitService
from app.domain.errors import GenerationError, UpstreamError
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


def _commit_service(client, audit, journal) -> CommitService:
    return CommitService(
        client,
        AuditTrail(audit),
        CommitAuthor("DevGate", "devgate@devgate.local"),
        journal,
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
async def test_no_changes_does_not_commit(container, audit):
    content = "# Payments API\n\nBody\n"
    fake = FakeIntegrationClient(current={"content": content, "sha": "base-sha"})

    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, content)

    async with container.uow_factory() as uow:
        uow.settings.add(settings)
        uow.generations.add(generation)
        await uow.flush()
        result = await _commit_service(fake, audit, container.journal).commit(
            uow,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await uow.commit()

    assert result.outcome == "no_changes"
    assert fake.commit_calls == []
    assert generation.execution.status == "skipped"
    assert generation.commit.status == "skipped"
    assert generation.execution.skip_reason == "no_changes"
    assert [event["code"] for event in container.journal.events] == ["commit_skipped"]
    assert container.journal.events[0]["details"]["reason"] == "no_changes"
    assert all(event["code"] != "failed" for event in container.journal.events)


@pytest.mark.asyncio
async def test_commit_uses_generation_branch_and_expected_sha(container, audit):
    content = "# Payments API\n\nBody\n"
    fake = FakeIntegrationClient(
        current={"content": "# Old\n", "sha": "base-sha"},
        commit_response={
            "commitSha": "c" * 40,
            "commitUrl": "https://github.com/acme/payments-api/commit/ccc",
        },
    )

    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, content, branch="release")

    async with container.uow_factory() as uow:
        uow.settings.add(settings)
        uow.generations.add(generation)
        await uow.flush()
        result = await _commit_service(fake, audit, container.journal).commit(
            uow,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await uow.commit()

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
    assert [event["code"] for event in container.journal.events] == [
        "commit_started",
        "committed",
    ]
    assert container.journal.events[1]["details"]["sha"] == "c" * 40


@pytest.mark.asyncio
async def test_content_conflict_marks_commit_failed(container, audit):
    content = "# Payments API\n\nBody\n"
    fake = FakeIntegrationClient(
        current={"content": "# Old\n", "sha": "base-sha"},
        commit_error=UpstreamError("integration-service", 409, "content_conflict"),
    )

    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, content)

    async with container.uow_factory() as uow:
        uow.settings.add(settings)
        uow.generations.add(generation)
        await uow.flush()
        result = await _commit_service(fake, audit, container.journal).commit(
            uow,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await uow.commit()

    assert result.outcome == "failed"
    assert result.reason == "content_conflict"
    assert generation.execution.status == "failed"
    assert generation.commit.status == "failed"
    assert generation.execution.skip_reason == "content_conflict"
    assert [event["code"] for event in container.journal.events] == [
        "commit_started",
        "commit_failed",
    ]
    assert container.journal.events[1]["details"]["reason"] == "content_conflict"
    assert all(event["code"] != "failed" for event in container.journal.events)


@pytest.mark.asyncio
async def test_commit_existing_requires_approved_review(container):
    service_id = uuid.uuid4()
    settings = _settings(service_id)
    settings.review_required = True
    generation = _generation(service_id, "# Payments API\n\nBody\n")
    generation.execution.status = "succeeded"
    generation.review.status = "pending"

    async with container.uow_factory() as uow:
        uow.settings.add(settings)
        uow.generations.add(generation)
        await uow.flush()
        with pytest.raises(GenerationError) as exc:
            await container.commit_gate.commit(uow, generation, actor_id="admin")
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


async def _commit_with_error(container, audit, error: UpstreamError):
    fake = FakeIntegrationClient(
        current={"content": "# Old\n", "sha": "base-sha"}, commit_error=error
    )
    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, "# Payments API\n\nBody\n")

    async with container.uow_factory() as uow:
        uow.settings.add(settings)
        uow.generations.add(generation)
        await uow.flush()
        result = await _commit_service(fake, audit, container.journal).commit(
            uow,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await uow.commit()
    return result, generation


# integration-service wraps GitHub errors as ProblemDetail(status, detail=<code>):
#   409 content_conflict, 409 branch_protected, 404 file_not_found, 503 "GitHub rate limit".
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "detail", "reason"),
    [
        (409, "content_conflict", "content_conflict"),
        (409, "branch_protected", "branch_protected"),
        (403, "Forbidden", "branch_protected"),
        (401, "Unauthorized", "integration_auth_failed"),
        (404, "file_not_found", "repository_not_found"),
        (503, "GitHub rate limit", "provider_rate_limited"),
        (429, "Too Many Requests", "provider_rate_limited"),
        (502, "GitHub отклонил коммит (HTTP 500)", "commit_failed"),
        (0, "connection refused", "commit_failed"),
    ],
)
async def test_commit_failure_reason_is_derived_from_upstream_error(
    container, audit, status, detail, reason
):
    result, generation = await _commit_with_error(
        container, audit, UpstreamError("integration-service", status, detail)
    )

    assert result.outcome == "failed"
    assert result.reason == reason
    assert generation.execution.status == "failed"
    assert generation.commit.status == "failed"
    assert [event.action for event in audit.events][-1] == "readme.generation.failed"
    assert audit.events[-1].payload["reason"] == reason


@pytest.mark.asyncio
async def test_commit_creates_file_when_target_is_missing(container, audit):
    fake = FakeIntegrationClient(
        current=None, commit_response={"commitSha": "d" * 40, "commitUrl": "https://x/commit/d"}
    )
    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, "# Payments API\n\nBody\n")
    generation.document.base_content_sha = None  # file did not exist when context was collected

    async with container.uow_factory() as uow:
        uow.settings.add(settings)
        uow.generations.add(generation)
        await uow.flush()
        result = await _commit_service(fake, audit, container.journal).commit(
            uow,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await uow.commit()

    assert result.outcome == "committed"
    assert fake.get_calls[0][1]["allow_not_found"] is True
    assert fake.commit_calls[0][1]["expected_content_sha"] is None
    assert generation.commit.sha == "d" * 40


@pytest.mark.asyncio
async def test_unreadable_target_file_fails_without_committing(container, audit):
    class BrokenRead(FakeIntegrationClient):
        async def get_file(self, *args, **kwargs):
            raise UpstreamError("integration-service", 502, "bad gateway")

    fake = BrokenRead(current=None)
    service_id = uuid.uuid4()
    settings = _settings(service_id)
    generation = _generation(service_id, "# Payments API\n\nBody\n")

    async with container.uow_factory() as uow:
        uow.settings.add(settings)
        uow.generations.add(generation)
        await uow.flush()
        result = await _commit_service(fake, audit, container.journal).commit(
            uow,
            generation,
            settings,
            auth_header="Bearer test",
            actor_id="00000000-0000-0000-0000-000000000000",
            target_label="Payments API",
        )
        await uow.commit()

    assert result.outcome == "failed"
    assert result.reason == "upstream_unavailable"
    assert fake.commit_calls == []
    assert [event["code"] for event in container.journal.events] == ["commit_failed"]
    assert container.journal.events[0]["details"]["reason"] == "upstream_unavailable"
