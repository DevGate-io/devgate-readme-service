"""Aggregate behaviour: state transitions live on the entities, not in services."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.errors import ConflictError, GenerationError
from app.domain.models import (
    GenerationCommit,
    GenerationDocument,
    GenerationExecution,
    GenerationReview,
    PushEventTarget,
    ReadmeGeneration,
    ReadmeSettings,
)


def _generation(**execution) -> ReadmeGeneration:
    return ReadmeGeneration(
        id=uuid.uuid4(),
        service_id=uuid.uuid4(),
        branch="main",
        version=1,
        execution=GenerationExecution(**{"status": "succeeded", "trigger": "push", **execution}),
        review=GenerationReview(status="pending"),
        commit=GenerationCommit(status="none", requested=False),
        document=GenerationDocument(content="# Draft\n", base_content="# Old\n"),
        created_by="admin",
    )


def _settings(**overrides) -> ReadmeSettings:
    values = {
        "service_id": uuid.uuid4(),
        "integration_id": uuid.uuid4(),
        "repo_full_name": "acme/payments-api",
        "branch": "main",
        "output_path": "README.md",
        "enabled": True,
        "review_required": True,
        "auto_commit": True,
        "commit_mode": "direct",
        "commit_marker": "[devgate-readme]",
        "skip_ci": True,
        "trigger_mode": "every_push",
        "cooldown_seconds": 120,
        "created_by": "admin",
        "updated_by": "admin",
    }
    values.update(overrides)
    return ReadmeSettings(**values)


def test_queue_builds_required_parts() -> None:
    generation = ReadmeGeneration.queue(
        service_id=uuid.uuid4(),
        branch="main",
        version=3,
        trigger="manual",
        trigger_ref="admin",
        source_sha=None,
        created_by="admin",
        commit_requested=True,
        template_id=uuid.uuid4(),
    )
    assert generation.is_queued
    assert generation.commit.requested is True
    assert generation.review is not None
    assert generation.requested_template_id is not None
    assert generation.llm is None and generation.document is None


def test_fail_moves_pending_commit_to_failed_and_records_duration() -> None:
    generation = _generation(status="running")
    started = datetime.now(UTC) - timedelta(seconds=2)
    generation.execution.started_at = started
    generation.commit.status = "pending"

    generation.fail("llm_failed", "timeout", now=started + timedelta(seconds=2))

    assert generation.execution.status == "failed"
    assert generation.execution.skip_reason == "llm_failed"
    assert generation.commit.status == "failed"
    assert generation.execution.duration_ms == 2000


def test_skip_superseded_also_supersedes_review() -> None:
    generation = _generation()
    generation.skip("superseded")
    assert (generation.execution.status, generation.commit.status) == ("skipped", "skipped")
    assert generation.review.status == "superseded"

    unchanged = _generation()
    unchanged.skip("no_changes")
    assert unchanged.review.status == "pending"


def test_edit_after_approval_resets_review_and_updates_diff() -> None:
    generation = _generation()
    generation.approve("reviewer", "ok")
    assert generation.review.reviewed_by == "reviewer"

    generation.edit_content(
        "# Draft\n\nEdited\n",
        output_path="README.md",
        actor="editor",
        review_required=True,
        comment=None,
    )
    assert generation.review.status == "pending"
    assert generation.review.reviewed_by is None
    assert generation.review.comment == "ok"
    assert generation.document is not None and "+Edited" in (generation.document.diff or "")


@pytest.mark.parametrize(
    ("execution_status", "commit_status", "code"),
    [
        ("running", "none", "generation_not_ready"),
        ("failed", "none", "generation_not_ready"),
        ("succeeded", "committed", "already_committed"),
        ("succeeded", "pending", "commit_in_progress"),
    ],
)
def test_review_and_commit_guards(execution_status, commit_status, code) -> None:
    generation = _generation(status=execution_status)
    generation.commit.status = commit_status

    assert generation.review_conflict() == code
    with pytest.raises(ConflictError) as review_exc:
        generation.approve("reviewer", None)
    assert review_exc.value.code == code
    with pytest.raises(GenerationError) as commit_exc:
        generation.ensure_ready_for_commit()
    assert commit_exc.value.code == code


def test_failed_commit_can_be_approved_again() -> None:
    generation = _generation(status="failed")
    generation.commit.status = "failed"
    assert generation.review_conflict() is None
    generation.ensure_ready_for_commit()


def test_settings_stale_and_follow_up_rules() -> None:
    generation = _generation(source_sha="a" * 40)
    settings = _settings(latest_seen_sha="b" * 40)

    assert settings.is_stale_for(generation)
    assert settings.unprocessed_push_after(generation) == "b" * 40

    settings.trigger_mode = "manual"
    assert settings.unprocessed_push_after(generation) is None
    settings.trigger_mode = "every_push"
    settings.branch = "release"
    assert settings.unprocessed_push_after(generation) is None


def test_settings_commit_rules_and_message() -> None:
    generation = _generation()
    settings = _settings()
    with pytest.raises(GenerationError) as exc:
        settings.ensure_can_commit(generation)
    assert exc.value.code == "review_required"

    generation.review.status = "approved"
    settings.ensure_can_commit(generation)
    message = settings.commit_message_for(generation)
    assert f"[devgate-readme] [gen:{generation.id}] [skip ci]" in message
    assert message.endswith("Provider: unknown")


def test_settings_cooldown() -> None:
    settings = _settings(cooldown_seconds=60)
    now = datetime.now(UTC)
    assert settings.cooldown_active(now - timedelta(seconds=10), now)
    assert not settings.cooldown_active(now - timedelta(seconds=61), now)
    assert not settings.cooldown_active(None, now)
    assert not _settings(cooldown_seconds=0).cooldown_active(now, now)


def test_settings_target_change_resets_markers() -> None:
    settings = _settings(last_commit_sha="c" * 40, latest_seen_sha="d" * 40)
    values = {
        "integration_id": settings.integration_id,
        "repo_full_name": "acme/other",
        "enabled": True,
    }
    settings.reconfigure(values, actor="admin")
    assert settings.last_commit_sha is None and settings.latest_seen_sha is None

    with pytest.raises(ConflictError):
        settings.reconfigure({"enabled": True, "repo_full_name": None}, actor="admin")


def test_push_target_mirrors_generation_outcome() -> None:
    target = PushEventTarget.for_settings(
        push_event_id=uuid.uuid4(), service_id=uuid.uuid4(), settings_id=uuid.uuid4()
    )
    generation = _generation(status="failed")
    target.sync_with(generation)
    assert (target.status, target.reason) == ("failed", "generation_failed")

    generation.skip("stale_settings")
    target.sync_with(generation)
    assert (target.status, target.reason) == ("skipped", "stale_settings")

    generation.execution.status = "succeeded"
    target.sync_with(generation)
    assert (target.status, target.reason) == ("done", None)
