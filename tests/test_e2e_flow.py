"""End-to-end flows over the real container; only the outside world is faked.

Faked: GitHub behind integration-service (stateful, enforces ``expectedContentSha``),
catalog/user directory, the LLM, RabbitMQ and Celery (a recorded generation id is run
by hand with ``generation_runner.run``).
"""

import hashlib
import json
import uuid
from typing import Any

import pytest
from sqlalchemy import select

from app.application.dto.scm import PushActor, PushCommit, PushRepository, ScmPushMessage
from app.domain.errors import UpstreamError, UpstreamNotFoundError
from app.domain.models import PushEventTarget, ReadmeGeneration, ReadmeSettings

INTEGRATION_ID = uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
SERVICE_ID = uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
REPO = "acme/payments-api"


def _blob_sha(content: str) -> str:
    return hashlib.sha1(content.encode()).hexdigest()  # noqa: S324 - mimics git blob ids


class FakeGithub:
    """Implements ``RepositoryGateway`` over an in-memory branch."""

    def __init__(self, files: dict[str, str]) -> None:
        self.files = dict(files)
        self.commits: list[dict[str, Any]] = []

    async def get_tree(self, integration_id, project, ref, auth_header) -> dict[str, Any]:
        return {
            "entries": [
                {"path": path, "type": "blob", "size": len(content)}
                for path, content in self.files.items()
            ]
        }

    async def get_file(
        self, integration_id, project, path, ref, auth_header, *, allow_not_found=False
    ):
        if path not in self.files:
            if allow_not_found:
                return None
            raise UpstreamNotFoundError("integration-service", "file_not_found")
        content = self.files[path]
        return {"path": path, "content": content, "sha": _blob_sha(content), "size": len(content)}

    async def list_commits(self, integration_id, project, ref, auth_header, *, per_page=20):
        return [{"sha": c["sha"], "message": c["message"]} for c in reversed(self.commits)]

    async def commit_file(
        self,
        integration_id,
        auth_header,
        *,
        project,
        branch,
        path,
        content,
        expected_content_sha,
        message,
        author_name,
        author_email,
    ) -> dict[str, Any]:
        current = self.files.get(path)
        current_sha = _blob_sha(current) if current is not None else None
        if current_sha != expected_content_sha:  # checkContentSha=true
            raise UpstreamError("integration-service", 409, "content_conflict")
        self.files[path] = content
        sha = hashlib.sha1(f"{len(self.commits)}{message}".encode()).hexdigest()  # noqa: S324
        self.commits.append(
            {
                "sha": sha,
                "message": message,
                "branch": branch,
                "author_name": author_name,
                "author_email": author_email,
            }
        )
        return {"commitSha": sha, "commitUrl": f"https://github.com/{project}/commit/{sha}"}


class FakeCatalog:
    async def get_service(self, service_id, auth_header) -> dict[str, Any]:
        return {
            "id": str(service_id),
            "name": "Payments API",
            "slug": "payments-api",
            "description": "Internal payments service",
            "language": "Python",
            "repoUrl": f"https://github.com/{REPO}",
        }

    async def get_project(self, project_id, auth_header) -> dict[str, Any]:
        return {}


class FakeTeams:
    async def get_team(self, team_id, auth_header) -> dict[str, Any]:
        return {}


def _readme(body: str = "Сервис обрабатывает платежи.") -> str:
    return (
        "# Payments API\n\n"
        + " ".join(
            [body + " Он хранит историю транзакций и публикует события для других команд."] * 3
        )
        + "\n\n## О проекте\n\nPayments API — внутренний сервис.\n\n"
        + "## Возможности\n\n- Приём платежей\n- История операций\n\n"
        + "## Быстрый старт\n\n```bash\npip install -e .\nmake run\n```\n\n"
        + "## Конфигурация\n\n| Переменная | Назначение |\n|---|---|\n| `DATABASE_URL` | БД |\n\n"
        + "## Структура проекта\n\nВсего записей: 3.\n"
    )


@pytest.fixture
def github() -> FakeGithub:
    return FakeGithub(
        {
            "pyproject.toml": "[project]\nname = 'payments-api'\ndependencies = ['fastapi']\n",
            "src/app.py": "print('hello')\n",
            "README.md": "# Old README\n\nWritten by hand.\n",
        }
    )


@pytest.fixture
def e2e(make_container, github):
    return make_container(catalog=FakeCatalog(), repository=github, teams=FakeTeams())


@pytest.fixture
def published(task_queue) -> list[uuid.UUID]:
    """Celery stand-in: remember what would have been enqueued."""
    return task_queue.published


@pytest.fixture
async def api(e2e, api_client):
    """``api_client`` is wired to ``container``; point it at the faked one instead."""
    from app.main import app
    from app.presentation.api.dependencies import provide_container

    app.dependency_overrides[provide_container] = lambda: e2e
    return api_client


def _push(
    *,
    after: str,
    delivery_id: str,
    message: str = "feat: add refunds",
    author: PushActor | None = None,
) -> ScmPushMessage:
    return ScmPushMessage(
        event_id=delivery_id,
        delivery_id=delivery_id,
        provider="github",
        integration_id=INTEGRATION_ID,
        repository=PushRepository(full_name=REPO, default_branch="main"),
        ref="refs/heads/main",
        branch="main",
        before="0" * 40,
        after=after,
        pusher=author,
        commits=[
            PushCommit(id=after, message=message, author=author, modified=["src/app.py"]),
        ],
        head_commit=PushCommit(id=after, message=message, author=author),
    )


async def _create_settings(session_factory, **overrides) -> uuid.UUID:
    values = {
        "service_id": SERVICE_ID,
        "integration_id": INTEGRATION_ID,
        "repo_full_name": REPO,
        "branch": "main",
        "output_path": "README.md",
        "enabled": True,
        "review_required": True,
        "trigger_mode": "every_push",
        "cooldown_seconds": 0,
        "created_by": "admin",
        "updated_by": "admin",
    }
    values.update(overrides)
    async with session_factory() as session:
        row = ReadmeSettings(**values)
        session.add(row)
        await session.commit()
        return row.id


# ---- push → draft → review → approve → commit → bot webhook ---------------------------


@pytest.mark.asyncio
async def test_push_to_commit_with_human_review(
    e2e, api, session_factory, github, llm, audit, published
):
    llm.response = _readme()
    settings_id = await _create_settings(session_factory)
    original_files = dict(github.files)

    # 1. push webhook -> one queued generation
    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    assert len(published) == 1
    generation_id = published[0]

    # 2. the worker produces a draft; nothing is committed
    await e2e.generation_runner.run(generation_id)
    assert github.files == original_files
    assert github.commits == []

    codes = [
        event["code"] for event in e2e.journal.events if event["generation_id"] == generation_id
    ]
    assert "task_published" in codes
    assert "worker_started" in codes
    stage_names = {
        event["stage"]
        for event in e2e.journal.events
        if event["generation_id"] == generation_id and event["code"] == "stage_started"
    }
    assert stage_names == {"context", "compose", "finalize"}
    assert "review_requested" in codes
    assert "succeeded" in codes
    succeeded = next(
        event
        for event in e2e.journal.events
        if event["generation_id"] == generation_id and event["code"] == "succeeded"
    )
    assert succeeded["details"] == {"review_status": "pending", "commit_status": "none"}

    draft = (await api.get(f"/readme/generations/{generation_id}")).json()
    assert draft["status"] == "succeeded"
    assert draft["reviewStatus"] == "pending"
    assert draft["commitStatus"] == "none"
    assert draft["trigger"] == "push"
    assert draft["sourceSha"] == "a" * 40
    assert draft["content"].startswith("# Payments API")
    assert draft["diff"]

    # only committed READMEs are served as "current"
    assert (await api.get(f"/readme/services/{SERVICE_ID}/readme")).status_code == 404

    # 3. reviewer edits the text
    edited = _readme("Сервис обрабатывает платежи и возвраты.")
    response = await api.patch(
        f"/readme/generations/{generation_id}/content",
        json={"content": edited, "comment": "добавил возвраты"},
    )
    assert response.status_code == 200
    assert response.json()["reviewStatus"] == "pending"
    assert response.json()["editedBy"]
    assert "возвраты" in response.json()["content"]
    assert github.commits == []

    events = [event for event in e2e.journal.events if event["generation_id"] == generation_id]
    edited_event = next(event for event in events if event["code"] == "content_edited")
    assert edited_event["details"]["actor"]
    assert "commit_started" not in [event["code"] for event in events]

    # 4. approve -> README lands in the repository
    response = await api.post(
        f"/readme/generations/{generation_id}/approve", json={"comment": "ok"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["reviewStatus"] == "approved"
    assert body["commitStatus"] == "committed"
    assert body["status"] == "succeeded"

    events = [event for event in e2e.journal.events if event["generation_id"] == generation_id]
    codes = [event["code"] for event in events]
    for code in ("review_approved", "commit_started", "committed"):
        assert code in codes

    assert len(github.commits) == 1
    commit = github.commits[0]
    assert (
        next(event for event in events if event["code"] == "committed")["details"]["sha"]
        == commit["sha"]
    )
    assert github.files["README.md"].startswith("# Payments API")
    assert "возвраты" in github.files["README.md"]
    assert "[devgate-readme]" in commit["message"]
    assert f"[gen:{generation_id}]" in commit["message"]
    assert commit["branch"] == "main"
    assert body["commitSha"] == commit["sha"]

    current = (await api.get(f"/readme/services/{SERVICE_ID}/readme")).json()
    assert current["generationId"] == str(generation_id)
    assert current["commitSha"] == commit["sha"]
    assert "возвраты" in current["content"]

    async with session_factory() as session:
        settings = await session.get(ReadmeSettings, settings_id)
        assert settings is not None
        assert settings.last_commit_sha == commit["sha"]

    # 5. GitHub reports our own commit back -> it must not start another generation
    await e2e.push_service.process(
        _push(
            after=commit["sha"],
            delivery_id="d-2",
            message=commit["message"],
            author=PushActor(name=commit["author_name"], email=commit["author_email"]),
        )
    )
    assert len(published) == 1
    async with session_factory() as session:
        targets = (
            await session.scalars(select(PushEventTarget).order_by(PushEventTarget.created_at))
        ).all()
        assert [(t.status, t.reason) for t in targets] == [
            ("done", None),
            ("skipped", "bot_commit"),
        ]
        assert len((await session.scalars(select(ReadmeGeneration))).all()) == 1

    # 6. the webhook is redelivered -> idempotent
    await e2e.push_service.process(
        _push(
            after=commit["sha"],
            delivery_id="d-2",
            message=commit["message"],
            author=PushActor(name=commit["author_name"], email=commit["author_email"]),
        )
    )
    assert len(published) == 1
    assert len(github.commits) == 1

    # audit trail: ids and statuses only, never the README text
    actions = [event.action for event in audit.events]
    for expected in ("readme.generated", "readme.review.requested", "readme.review.approved"):
        assert expected in actions
    assert all("возвраты" not in str(event.payload) for event in audit.events)
    assert all(event.notification_id is None for event in audit.events)


@pytest.mark.asyncio
async def test_approve_of_unchanged_readme_is_skipped_no_changes(
    e2e, api, session_factory, github, llm, published
):
    """The LLM reproduces what is already in the repository: approve commits nothing."""
    existing = _readme()
    github.files["README.md"] = existing
    llm.response = existing
    await _create_settings(session_factory)

    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    await e2e.generation_runner.run(published[0])
    response = await api.post(f"/readme/generations/{published[0]}/approve", json={})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "skipped"
    assert body["skipReason"] == "no_changes"
    assert github.commits == []

    events = [event for event in e2e.journal.events if event["generation_id"] == published[0]]
    codes = [event["code"] for event in events]
    assert "commit_skipped" in codes
    assert next(event for event in events if event["code"] == "commit_skipped")["details"] == {
        "reason": "no_changes"
    }
    assert "failed" not in codes


@pytest.mark.asyncio
async def test_readme_changed_during_review_is_not_overwritten(
    e2e, api, session_factory, github, llm, published
):
    """Optimistic commit: a hand edit made while the draft waits for review wins."""
    llm.response = _readme()
    await _create_settings(session_factory)

    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    await e2e.generation_runner.run(published[0])
    github.files["README.md"] = "# Someone edited this meanwhile\n"

    response = await api.post(f"/readme/generations/{published[0]}/approve", json={})

    # approve answers with the generation itself; the failed commit is part of its state
    assert response.status_code == 200, response.text
    assert response.json()["reviewStatus"] == "approved"
    assert response.json()["commitStatus"] == "failed"
    assert github.files["README.md"] == "# Someone edited this meanwhile\n"
    assert github.commits == []

    detail = (await api.get(f"/readme/generations/{published[0]}")).json()
    assert detail["status"] == "failed"
    assert detail["skipReason"] == "content_conflict"
    assert detail["content"], "the reviewed text must survive a failed commit"

    events = [event for event in e2e.journal.events if event["generation_id"] == published[0]]
    codes = [event["code"] for event in events]
    assert "commit_started" in codes
    assert "commit_failed" in codes
    assert next(event for event in events if event["code"] == "commit_failed")["details"] == {
        "reason": "content_conflict"
    }
    assert "failed" not in codes


@pytest.mark.asyncio
async def test_failed_commit_can_be_approved_again(
    e2e, api, session_factory, github, llm, published
):
    llm.response = _readme()
    await _create_settings(session_factory)
    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    await e2e.generation_runner.run(published[0])

    github.files["README.md"] = "# Someone edited this meanwhile\n"
    await api.post(f"/readme/generations/{published[0]}/approve", json={})
    assert github.commits == []

    # the conflict is resolved on the repository side (blob is back to what was read)
    github.files["README.md"] = "# Old README\n\nWritten by hand.\n"
    retry = await api.post(f"/readme/generations/{published[0]}/approve", json={})

    assert retry.status_code == 200, retry.text
    assert retry.json()["commitStatus"] == "committed"
    assert len(github.commits) == 1


@pytest.mark.asyncio
async def test_new_push_supersedes_unreviewed_draft(
    e2e, api, session_factory, github, llm, published
):
    llm.response = _readme()
    await _create_settings(session_factory)

    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    await e2e.generation_runner.run(published[0])
    await e2e.push_service.process(_push(after="b" * 40, delivery_id="d-2"))
    await e2e.generation_runner.run(published[1])

    old = (await api.get(f"/readme/generations/{published[0]}")).json()
    new = (await api.get(f"/readme/generations/{published[1]}")).json()
    assert old["reviewStatus"] == "superseded"
    assert new["reviewStatus"] == "pending"

    stale = await api.post(f"/readme/generations/{published[0]}/approve", json={})
    assert stale.status_code == 409
    assert github.commits == []
    assert not any(
        event["code"] == "commit_started"
        for event in e2e.journal.events
        if event["generation_id"] == published[0]
    )

    fresh = await api.post(f"/readme/generations/{published[1]}/approve", json={})
    assert fresh.status_code == 200, fresh.text
    assert len(github.commits) == 1


@pytest.mark.asyncio
async def test_rejected_draft_never_reaches_the_repository(
    e2e, api, session_factory, github, llm, published
):
    llm.response = _readme()
    await _create_settings(session_factory)
    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    await e2e.generation_runner.run(published[0])

    rejected = await api.post(
        f"/readme/generations/{published[0]}/reject", json={"comment": "не годится"}
    )
    assert rejected.status_code == 200
    assert rejected.json()["reviewStatus"] == "rejected"

    assert github.commits == []
    assert (await api.get(f"/readme/services/{SERVICE_ID}/readme")).status_code == 404
    events = [event for event in e2e.journal.events if event["generation_id"] == published[0]]
    assert [event["code"] for event in events].count("review_rejected") == 1


@pytest.mark.asyncio
async def test_llm_outage_fails_generation_and_leaves_repository_untouched(
    e2e, api, session_factory, github, llm, published
):
    from app.domain.errors import LlmError

    async def broken_chat(*_args, **_kwargs):
        raise LlmError("ollama unreachable", retryable=True)

    llm.chat = broken_chat  # type: ignore[method-assign]
    await _create_settings(session_factory)
    original = dict(github.files)

    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    await e2e.generation_runner.run(published[0])

    detail = (await api.get(f"/readme/generations/{published[0]}")).json()
    assert detail["status"] == "failed"
    assert detail["skipReason"] == "llm_failed"
    assert github.files == original
    assert github.commits == []

    events = [event for event in e2e.journal.events if event["generation_id"] == published[0]]
    codes = [event["code"] for event in events]
    assert "stage_failed" in codes
    assert [event["stage"] for event in events if event["code"] == "stage_failed"] == ["compose"]
    assert "failed" in codes
    assert "succeeded" not in codes


@pytest.mark.asyncio
async def test_generation_logs_are_correlated_timed_and_free_of_content(
    e2e, session_factory, github, llm, published, json_logs
):
    marker = "УНИКАЛЬНЫЙ-ТЕКСТ-ГЕНЕРАЦИИ"
    llm.response = _readme(marker)
    github.files["src/app.py"] = "print('UNIQUE-SOURCE-FILE-BODY')\n"
    await _create_settings(session_factory)

    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    await e2e.generation_runner.run(published[0])

    entries = json_logs()
    generation_id = str(published[0])

    # push side: the evaluation line ties the delivery, the event and the new generation together
    [evaluated] = [e for e in entries if e["message"] == "push evaluated"]
    assert evaluated["delivery_id"] == "d-1"
    assert evaluated["repo"] == REPO
    assert evaluated["service_id"] == str(SERVICE_ID)
    assert (evaluated["status"], evaluated["generation_id"]) == ("queued", generation_id)
    assert evaluated["push_event_id"]

    # worker side: every line of the run carries the generation, stages are timed
    run = [e for e in entries if e.get("generation_id") == generation_id]
    stages = {e["stage"]: e for e in run if "stage" in e}
    assert set(stages) == {"context", "compose", "finalize"}
    assert all(e["status"] == "ok" and e["duration_ms"] >= 0 for e in stages.values())

    [finished] = [e for e in run if e["message"] == "generation finished"]
    assert finished["service_id"] == str(SERVICE_ID)
    assert finished["branch"] == "main"
    assert finished["trigger"] == "push"
    assert finished["status"] == "succeeded"
    assert finished["review_status"] == "pending"
    assert finished["commit_status"] == "none"
    assert finished["duration_ms"] is not None

    # neither the README, the prompt nor repository files are ever logged
    dump = json.dumps(entries, ensure_ascii=False)
    assert marker not in dump
    assert "UNIQUE-SOURCE-FILE-BODY" not in dump


@pytest.mark.asyncio
async def test_failed_stage_is_logged_with_its_error_type(
    e2e, session_factory, llm, published, json_logs
):
    from app.domain.errors import LlmError

    async def broken_chat(*_args, **_kwargs):
        raise LlmError("ollama unreachable")

    llm.chat = broken_chat  # type: ignore[method-assign]
    await _create_settings(session_factory)

    await e2e.push_service.process(_push(after="a" * 40, delivery_id="d-1"))
    await e2e.generation_runner.run(published[0])

    run = [e for e in json_logs() if e.get("generation_id") == str(published[0])]
    [compose] = [e for e in run if e.get("stage") == "compose"]
    assert (compose["status"], compose["error_type"]) == ("error", "StepFailed")
    [finished] = [e for e in run if e["message"] == "generation finished"]
    assert (finished["status"], finished["reason"]) == ("failed", "llm_failed")


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["queued", "running"])
async def test_cancel_push_prevents_legacy_commit(
    when, e2e, api, session_factory, llm, github, published
):
    await _create_settings(session_factory, review_required=False, auto_commit=True)
    await e2e.push_service.process(_push(after="d" * 40, delivery_id="cancel-me"))
    (generation_id,) = published
    url = f"/readme/generations/{generation_id}"

    if when == "queued":
        assert (await api.post(f"{url}/cancel")).status_code == 204
    else:

        async def cancel_during_llm(*_args):
            assert (await api.get(url)).json()["status"] == "running"
            assert (await api.post(f"{url}/cancel")).status_code == 204
            return _readme()

        llm.chat = cancel_during_llm

    await e2e.generation_runner.run(generation_id)
    assert (await api.post(f"{url}/cancel")).status_code == 204
    result = (await api.get(url)).json()
    assert result["status"] == "cancelled"
    assert result["reviewStatus"] == "none"
    assert result["content"] is None
    assert result["finishedAt"]
    assert github.commits == []
    target = (await api.get("/readme/push-events")).json()[0]["targets"][0]
    assert (target["status"], target["reason"]) == ("skipped", "cancelled")
    assert any(
        event["code"] == "cancelled"
        for event in e2e.journal.events
        if event["generation_id"] == generation_id
    )


@pytest.mark.asyncio
async def test_model_choice_for_push_and_manual_run(e2e, api, session_factory, llm, published):
    created = await api.post(
        "/readme/llm/providers",
        json={
            "name": "Multiple models",
            "kind": "openai",
            "baseUrl": "https://example.com/v1",
            "model": "default",
            "models": ["push-model", "manual-model"],
        },
    )
    provider_id = uuid.UUID(created.json()["id"])
    await _create_settings(session_factory, provider_id=provider_id, model="push-model")
    used_models = []

    async def chat(config, _system, _user):
        used_models.append(config.model)
        return _readme()

    llm.chat = chat
    await e2e.push_service.process(_push(after="a" * 40, delivery_id="with-model"))
    await e2e.generation_runner.run(published[-1])

    endpoint = f"/readme/services/{SERVICE_ID}/generate"
    rejected = await api.post(endpoint, json={"model": "unknown-model"})
    assert rejected.status_code == 409

    accepted = await api.post(endpoint, json={"model": "manual-model"})
    assert accepted.status_code == 202
    await e2e.generation_runner.run(published[-1])
    assert used_models == ["push-model", "manual-model"]
