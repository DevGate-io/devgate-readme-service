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


async def _settings(session_factory, service_id, **overrides):
    values = {
        "service_id": service_id,
        "integration_id": uuid.uuid4(),
        "repo_full_name": "acme/payments-api",
        "branch": "main",
        "output_path": "README.md",
        "enabled": True,
        "created_by": "admin",
        "updated_by": "admin",
    }
    values.update(overrides)
    async with session_factory() as session:
        row = ReadmeSettings(**values)
        session.add(row)
        await session.commit()
        return row.id


@pytest.mark.asyncio
async def test_current_readme_returns_latest_committed(api_client, session_factory):
    service_id = uuid.uuid4()
    async with session_factory() as session:
        session.add(
            ReadmeGeneration(
                service_id=service_id,
                branch="main",
                version=1,
                execution=GenerationExecution(status="succeeded", trigger="manual"),
                review=GenerationReview(status="approved"),
                commit=GenerationCommit(status="committed", sha="c" * 40),
                document=GenerationDocument(content="# Payments API\n"),
                created_by="admin",
            )
        )
        await session.commit()

    response = await api_client.get(f"/readme/services/{service_id}/readme")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["content"] == "# Payments API\n"
    assert data["commitStatus"] == "committed"


@pytest.mark.asyncio
async def test_current_readme_404_when_never_generated(api_client):
    response = await api_client.get(f"/readme/services/{uuid.uuid4()}/readme")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_generation_list_detail_and_diff(api_client, session_factory):
    service_id = uuid.uuid4()
    async with session_factory() as session:
        generation = ReadmeGeneration(
            service_id=service_id,
            branch="main",
            version=3,
            execution=GenerationExecution(status="succeeded", trigger="manual"),
            review=GenerationReview(status="pending"),
            commit=GenerationCommit(status="none"),
            document=GenerationDocument(content="# New\n", diff="--- README.md\n+++ README.md\n"),
            created_by="admin",
        )
        session.add(generation)
        await session.commit()
        generation_id = generation.id

    response = await api_client.get(f"/readme/services/{service_id}/generations")
    assert response.status_code == 200
    assert [item["version"] for item in response.json()] == [3]

    response = await api_client.get(f"/readme/generations/{generation_id}")
    assert response.status_code == 200
    assert response.json()["status"] == "succeeded"

    response = await api_client.get(f"/readme/generations/{generation_id}/diff")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "README.md" in response.text

    response = await api_client.get(f"/readme/generations/{uuid.uuid4()}")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_generation_list_pagination_and_total_header(api_client, session_factory):
    service_id = uuid.uuid4()
    async with session_factory() as session:
        for version in (1, 2, 3):
            session.add(
                ReadmeGeneration(
                    service_id=service_id,
                    branch="main",
                    version=version,
                    execution=GenerationExecution(status="succeeded", trigger="manual"),
                    review=GenerationReview(status="approved"),
                    commit=GenerationCommit(status="committed", sha=f"{version}" * 40),
                    created_by="admin",
                )
            )
        await session.commit()

    response = await api_client.get(
        f"/readme/services/{service_id}/generations", params={"limit": 2, "offset": 1}
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Total-Count"] == "3"
    assert len(response.json()) == 2

    response = await api_client.get(f"/readme/services/{uuid.uuid4()}/generations")
    assert response.status_code == 200
    assert response.headers["X-Total-Count"] == "0"


@pytest.mark.asyncio
async def test_invalid_uuid_returns_400(api_client):
    response = await api_client.get("/readme/generations/not-a-uuid")
    assert response.status_code == 400
    assert response.json()["message"] == "invalid generationId"


@pytest.mark.asyncio
async def test_generate_rejects_disabled_settings(api_client, session_factory):
    service_id = uuid.uuid4()
    await _settings(session_factory, service_id, enabled=False)

    response = await api_client.post(
        f"/readme/services/{service_id}/generate", json={"commit": False}
    )
    assert response.status_code == 409
    assert "disabled" in response.json()["message"]


@pytest.mark.asyncio
async def test_generate_commit_requires_admin(api_client, session_factory):
    from app.infrastructure.security.jwt import AuthenticatedUser
    from app.main import app
    from app.presentation.api.dependencies import require_auth

    service_id = uuid.uuid4()
    await _settings(session_factory, service_id)
    app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
        sub="member@devgate.local", user_id="member-id", role="MEMBER", token="test"
    )
    try:
        response = await api_client.post(
            f"/readme/services/{service_id}/generate", json={"commit": True}
        )
    finally:
        app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
            sub="admin@devgate.local", user_id="admin-id", role="ADMIN", token="test"
        )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_retry_requires_failed_generation(api_client, session_factory):
    async with session_factory() as session:
        generation = ReadmeGeneration(
            service_id=uuid.uuid4(),
            branch="main",
            version=1,
            execution=GenerationExecution(status="succeeded", trigger="manual"),
            review=GenerationReview(status="pending"),
            commit=GenerationCommit(status="none"),
            document=GenerationDocument(content="# Done\n"),
            created_by="admin",
        )
        session.add(generation)
        await session.commit()
        generation_id = generation.id

    response = await api_client.post(f"/readme/generations/{generation_id}/retry")
    assert response.status_code == 409
    assert "generation_not_retryable" in response.json()["message"]


@pytest.mark.asyncio
async def test_template_validate_endpoint(api_client):
    response = await api_client.post(
        "/readme/templates/validate", json={"content": "# {{ facts.name }}\n"}
    )
    assert response.status_code == 200
    assert response.json() == {"valid": True}

    response = await api_client.post(
        "/readme/templates/validate", json={"content": '{% include "secret.md" %}'}
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_push_events_filters(api_client, session_factory):
    service_id = uuid.uuid4()
    async with session_factory() as session:
        event = PushEvent(
            delivery_id="delivery-1",
            integration_id=uuid.uuid4(),
            repo_full_name="acme/payments-api",
            ref="refs/heads/main",
            branch="main",
            after_sha="b" * 40,
            commits=[],
        )
        session.add(event)
        await session.flush()
        session.add(
            PushEventTarget(
                push_event_id=event.id,
                service_id=service_id,
                settings_id=uuid.uuid4(),
                status="queued",
            )
        )
        await session.commit()

    response = await api_client.get(
        "/readme/push-events", params={"status": "queued", "serviceId": str(service_id)}
    )
    assert response.status_code == 200
    assert len(response.json()) == 1

    response = await api_client.get("/readme/push-events", params={"status": "skipped"})
    assert response.status_code == 200
    assert response.json() == []

    response = await api_client.get("/readme/push-events", params={"serviceId": "broken"})
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_settings_update_requires_admin(api_client, session_factory):
    from app.infrastructure.security.jwt import AuthenticatedUser
    from app.main import app
    from app.presentation.api.dependencies import require_auth

    app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
        sub="member@devgate.local", user_id="member-id", role="MEMBER", token="test"
    )
    try:
        response = await api_client.put(
            f"/readme/services/{uuid.uuid4()}/settings", json={"branch": "main"}
        )
    finally:
        app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
            sub="admin@devgate.local", user_id="admin-id", role="ADMIN", token="test"
        )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_settings_lookup_is_scoped_by_service(api_client, session_factory):
    service_id = uuid.uuid4()
    await _settings(session_factory, service_id, repo_full_name="acme/one")

    response = await api_client.get(f"/readme/services/{service_id}/settings")
    assert response.status_code == 200
    assert response.json()["repoFullName"] == "acme/one"

    async with session_factory() as session:
        rows = (await session.scalars(select(ReadmeSettings))).all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_member_can_cancel_own_active_generation_only(api_client, session_factory, audit):
    from app.infrastructure.security.jwt import AuthenticatedUser
    from app.main import app
    from app.presentation.api.dependencies import require_auth

    member_id = str(uuid.uuid4())
    app.dependency_overrides[require_auth] = lambda: AuthenticatedUser(
        sub="member", user_id=member_id, role="MEMBER"
    )
    for owner, status, expected in (
        (member_id, "queued", 204),
        (str(uuid.uuid4()), "running", 404),
        (member_id, "succeeded", 409),
    ):
        async with session_factory() as session:
            generation = ReadmeGeneration(
                service_id=uuid.uuid4(),
                branch="main",
                version=1,
                execution=GenerationExecution(status=status, trigger="manual"),
                review=GenerationReview(status="none"),
                commit=GenerationCommit(status="none"),
                created_by=owner,
            )
            session.add(generation)
            await session.commit()
            url = f"/readme/generations/{generation.id}"
        assert (await api_client.post(f"{url}/cancel")).status_code == expected
        result = await api_client.get(url)
        assert result.json()["status"] == ("cancelled" if expected == 204 else status)
        if expected == 204:
            assert (await api_client.post(f"{url}/cancel")).status_code == 204

    [notification] = audit.events
    assert notification.action == "readme.run.cancelled"
    assert notification.actor_id == member_id


@pytest.mark.asyncio
async def test_provider_keeps_available_models(api_client):
    response = await api_client.post(
        "/readme/llm/providers",
        json={
            "name": "Multiple models",
            "kind": "openai",
            "baseUrl": "https://example.com/v1",
            "model": "default",
            "models": ["alternative", "alternative"],
        },
    )
    assert response.status_code == 201
    assert response.json()["models"] == ["default", "alternative"]


@pytest.mark.asyncio
async def test_catalog_uses_stored_key_only_for_matching_base_url(api_client, llm, monkeypatch):
    received = []

    async def list_models(config):
        received.append(config.api_key)
        return ["model-a"]

    monkeypatch.setattr(llm, "list_models", list_models, raising=False)
    created = await api_client.post(
        "/readme/llm/providers",
        json={
            "name": "Catalog provider",
            "kind": "openai",
            "baseUrl": "https://provider.test/v1",
            "model": "model-a",
            "apiKey": "stored-key",
        },
    )
    assert created.status_code == 201
    assert created.json()["models"] == ["model-a"]
    endpoint = "/readme/llm/providers/discover-models"
    body = {"providerId": created.json()["id"], "kind": "openai"}
    for url in ("https://provider.test/v1/", "https://other.test/v1"):
        response = await api_client.post(endpoint, json=body | {"baseUrl": url})
        assert response.status_code == 200
        assert response.json() == ["model-a"]
    assert received == ["stored-key", None]


@pytest.mark.asyncio
async def test_custom_key_header_round_trip(api_client, llm, monkeypatch):
    received = []

    async def list_models(config):
        received.append((config.api_key_header, config.api_key))
        return ["model-a"]

    monkeypatch.setattr(llm, "list_models", list_models, raising=False)
    base = "/readme/llm/providers"
    payload = {
        "name": "Custom auth",
        "kind": "ollama",
        "baseUrl": "https://provider.test",
        "model": "model-a",
        "apiKey": "stored-key",
    }
    for invalid in ("Host", "x key", "x-key\r\nAuthorization"):
        response = await api_client.post(base, json=payload | {"apiKeyHeader": invalid})
        assert response.status_code == 422

    response = await api_client.post(base, json=payload | {"apiKeyHeader": "X-API-Key"})
    assert response.status_code == 201
    assert response.json()["apiKeyHeader"] == "X-API-Key"
    assert "stored-key" not in response.text
    provider_id = response.json()["id"]

    discovery = {"providerId": provider_id, "kind": "ollama", "baseUrl": payload["baseUrl"]}
    assert (await api_client.post(f"{base}/discover-models", json=discovery)).json() == ["model-a"]
    assert received == [("X-API-Key", "stored-key")]

    changed = await api_client.patch(f"{base}/{provider_id}", json={"apiKeyHeader": None})
    assert changed.status_code == 200
    assert changed.json()["apiKeyHeader"] is None
    assert changed.json()["hasApiKey"]


@pytest.mark.asyncio
async def test_provider_accepts_anthropic_and_validates_chat_path(api_client):
    url = "/readme/llm/providers"
    body = {
        "name": "Claude",
        "kind": "anthropic",
        "baseUrl": "https://provider.test/proxy",
        "model": "claude",
        "chatPath": "/v1/messages",
    }
    result = await api_client.post(url, json=body)
    assert result.status_code == 201
    provider_url = f"{url}/{result.json()['id']}"
    assert (await api_client.get(provider_url)).json()["chatPath"] == "/v1/messages"
    for invalid in ("https://other.test/x", "//other.test/x", "/../x", "/messages?q=1"):
        result = await api_client.patch(provider_url, json={"chatPath": invalid})
        assert result.status_code == 422
    result = await api_client.patch(provider_url, json={"chatPath": None})
    assert result.status_code == 200 and result.json()["chatPath"] is None
