import uuid

import pytest
from sqlalchemy import select

from app.domain.models import (
    GenerationCommit,
    GenerationDocument,
    GenerationExecution,
    GenerationReview,
    PushEvent,
    PushEventTarget,
    ReadmeGeneration,
    ReadmeSettings,
)
from app.infrastructure.security.jwt import AuthenticatedUser
from app.main import app
from app.presentation.api.dependencies import require_auth


@pytest.mark.asyncio
async def test_settings_upsert_and_get(api_client):
    service_id = uuid.uuid4()
    payload = {
        "integrationId": str(uuid.uuid4()),
        "repoFullName": "acme/payments-api",
        "branch": "main",
        "outputPath": "README.md",
        "enabled": True,
        "autoCommit": True,
        "commitMode": "direct",
        "commitMarker": "[devgate-readme]",
        "skipCi": True,
        "triggerMode": "every_push",
        "cooldownSeconds": 60,
    }

    response = await api_client.put(f"/readme/services/{service_id}/settings", json=payload)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["serviceId"] == str(service_id)
    assert data["configured"] is True
    assert data["enabled"] is True
    assert data["reviewRequired"] is True
    assert data["repoFullName"] == "acme/payments-api"

    response = await api_client.get(f"/readme/services/{service_id}/settings")
    assert response.status_code == 200
    assert response.json()["branch"] == "main"

    response = await api_client.get(f"/readme/services/{uuid.uuid4()}/settings")
    assert response.status_code == 200
    assert response.json()["configured"] is False


@pytest.mark.asyncio
async def test_settings_requires_repository_when_enabled(api_client):
    service_id = uuid.uuid4()
    response = await api_client.put(
        f"/readme/services/{service_id}/settings",
        json={"enabled": True},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_settings_rejects_unsafe_output_path(api_client):
    response = await api_client.put(
        f"/readme/services/{uuid.uuid4()}/settings",
        json={"outputPath": "../README.md"},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_template_crud(api_client):
    body = {
        "name": "Team template",
        "description": "test",
        "content": "# {{ facts.name }}\n\n## О проекте\n\nText\n",
        "requiredSections": ["О проекте"],
        "language": "ru",
        "isDefault": True,
    }
    response = await api_client.post("/readme/templates", json=body)
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["isDefault"] is True

    response = await api_client.get("/readme/templates")
    assert response.status_code == 200
    assert len(response.json()) == 1

    response = await api_client.post("/readme/templates", json=body)
    assert response.status_code == 409

    bad = {**body, "name": "Bad", "content": '{% include "x.md" %}'}
    response = await api_client.post("/readme/templates", json=bad)
    assert response.status_code == 400

    response = await api_client.patch(
        f"/readme/templates/{created['id']}",
        json={"description": "updated", "requiredSections": ["О проекте", "Возможности"]},
    )
    assert response.status_code == 200
    assert response.json()["description"] == "updated"

    response = await api_client.delete(f"/readme/templates/{created['id']}")
    assert response.status_code == 204
    response = await api_client.get("/readme/templates")
    assert response.json() == []

    response = await api_client.get("/readme/templates", params={"include_inactive": "true"})
    assert response.status_code == 200
    assert response.json()[0]["isActive"] is False

    response = await api_client.patch(
        f"/readme/templates/{created['id']}", json={"isActive": True}
    )
    assert response.status_code == 200
    assert response.json()["isActive"] is True


@pytest.mark.asyncio
async def test_provider_crud_masks_key(api_client):
    body = {
        "name": "Local Ollama",
        "kind": "ollama",
        "baseUrl": "http://ollama:11434",
        "model": "qwen2.5-coder:7b",
        "apiKey": "super-secret-key",
        "isDefault": True,
    }
    response = await api_client.post("/readme/llm/providers", json=body)
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["hasApiKey"] is True
    assert data["apiKeyMasked"].startswith("****")
    assert "super-secret-key" not in response.text

    response = await api_client.patch(
        f"/readme/llm/providers/{data['id']}", json={"clearApiKey": True}
    )
    assert response.status_code == 200
    assert response.json()["hasApiKey"] is False

    response = await api_client.delete(f"/readme/llm/providers/{data['id']}")
    assert response.status_code == 204
    response = await api_client.get("/readme/llm/providers")
    assert response.json() == []

    response = await api_client.get("/readme/llm/providers", params={"include_inactive": "true"})
    assert response.status_code == 200
    assert response.json()[0]["isActive"] is False

    response = await api_client.patch(
        f"/readme/llm/providers/{data['id']}", json={"isActive": True}
    )
    assert response.status_code == 200
    assert response.json()["isActive"] is True


@pytest.mark.asyncio
async def test_generation_requires_settings(api_client):
    response = await api_client.post(
        f"/readme/services/{uuid.uuid4()}/generate", json={"commit": False}
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_push_events_endpoint(api_client, session_factory):
    service_id = uuid.uuid4()
    integration_id = uuid.uuid4()
    settings_id = uuid.uuid4()
    async with session_factory() as session:
        event = PushEvent(
            delivery_id="delivery-1",
            integration_id=integration_id,
            repo_full_name="acme/payments-api",
            ref="refs/heads/main",
            branch="main",
            before_sha="a" * 40,
            after_sha="b" * 40,
            commits=[],
        )
        session.add(event)
        await session.flush()
        session.add(
            PushEventTarget(
                push_event_id=event.id,
                service_id=service_id,
                settings_id=settings_id,
                status="skipped",
                reason="disabled",
            )
        )
        await session.commit()

    response = await api_client.get("/readme/push-events")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["deliveryId"] == "delivery-1"
    assert data[0]["targets"][0]["status"] == "skipped"


@pytest.mark.asyncio
async def test_settings_target_change_resets_last_commit(api_client, session_factory):
    service_id = uuid.uuid4()
    integration_id = uuid.uuid4()
    async with session_factory() as session:
        row = ReadmeSettings(
            service_id=service_id,
            integration_id=integration_id,
            repo_full_name="acme/one",
            branch="main",
            output_path="README.md",
            enabled=True,
            created_by="u",
            updated_by="u",
            last_commit_sha="c" * 40,
            latest_seen_sha="d" * 40,
        )
        session.add(row)
        await session.commit()

    response = await api_client.put(
        f"/readme/services/{service_id}/settings",
        json={
            "integrationId": str(integration_id),
            "repoFullName": "acme/two",
            "enabled": True,
            "branch": "main",
            "outputPath": "README.md",
        },
    )
    assert response.status_code == 200
    async with session_factory() as session:
        row = await session.scalar(
            select(ReadmeSettings).where(ReadmeSettings.service_id == service_id)
        )
        assert row is not None
        assert row.last_commit_sha is None
        assert row.latest_seen_sha is None


@pytest.mark.asyncio
async def test_review_edit_reject_and_approve(api_client, session_factory, monkeypatch):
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
        generation = ReadmeGeneration(
            service_id=service_id,
            branch="main",
            version=1,
            execution=GenerationExecution(status="succeeded", trigger="manual"),
            review=GenerationReview(status="pending"),
            commit=GenerationCommit(status="none"),
            document=GenerationDocument(
                content="# Payments API\n\nOriginal\n",
                original_content="# Payments API\n\nOriginal\n",
                base_content="# Payments API\n\nOld\n",
                base_content_sha="base-sha",
            ),
            created_by="admin",
        )
        session.add(generation)
        await session.commit()
        generation_id = generation.id

    response = await api_client.patch(
        f"/readme/generations/{generation_id}/content",
        json={"content": "# Payments API\n\nEdited by reviewer\n", "comment": "fix wording"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["reviewStatus"] == "pending"
    assert data["content"] == "# Payments API\n\nEdited by reviewer\n"
    assert data["editedBy"] == "admin-id"
    assert "Edited by reviewer" in data["diff"]

    response = await api_client.post(
        f"/readme/generations/{generation_id}/reject",
        json={"comment": "needs more details"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["reviewStatus"] == "rejected"
    assert response.json()["reviewComment"] == "needs more details"

    response = await api_client.patch(
        f"/readme/generations/{generation_id}/content",
        json={"content": "# Payments API\n\nDetails added\n"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["reviewStatus"] == "pending"

    async def fake_commit(_self, session, generation, *, actor_id):
        generation.execution.status = "succeeded"
        generation.commit.status = "committed"
        generation.commit.sha = "c" * 40
        generation.commit.url = "https://github.com/acme/payments-api/commit/ccc"
        await session.commit()

    monkeypatch.setattr(
        "app.application.services.generation_service.GenerationService.commit_existing_generation",
        fake_commit,
    )

    response = await api_client.post(
        f"/readme/generations/{generation_id}/approve",
        json={"comment": "looks good"},
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["reviewStatus"] == "approved"
    assert data["reviewedBy"] == "admin-id"
    assert data["reviewComment"] == "looks good"
    assert data["commitStatus"] == "committed"
    assert data["commitSha"] == "c" * 40


@pytest.mark.asyncio
async def test_approve_superseded_generation_returns_409(api_client, session_factory):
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
        generation = ReadmeGeneration(
            service_id=service_id,
            branch="main",
            version=1,
            execution=GenerationExecution(
                status="skipped", trigger="manual", skip_reason="superseded"
            ),
            review=GenerationReview(status="superseded"),
            commit=GenerationCommit(status="skipped"),
            document=GenerationDocument(content="# Payments API\n\nOld\n"),
            created_by="admin",
        )
        session.add(generation)
        await session.commit()
        generation_id = generation.id

    response = await api_client.post(
        f"/readme/generations/{generation_id}/approve",
        json={"comment": "late approval"},
    )
    assert response.status_code == 409, response.text
    assert response.json()["message"] == "generation_superseded"


@pytest.mark.asyncio
async def test_review_requires_reviewer_role(api_client):
    app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
        sub="member@devgate.local", user_id="member-id", role="MEMBER", token="test"
    )
    try:
        response = await api_client.patch(
            f"/readme/generations/{uuid.uuid4()}/content",
            json={"content": "# Payments API\n\nText\n"},
        )
    finally:
        app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
            sub="admin@devgate.local", user_id="admin-id", role="ADMIN", token="test"
        )
    assert response.status_code == 403
