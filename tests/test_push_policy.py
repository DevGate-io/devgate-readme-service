"""Stateless push trigger rules."""

import uuid

import pytest

from app.application.dto.scm import PushActor, PushCommit, PushRepository, ScmPushMessage
from app.application.services.push import BotIdentity, PushTriggerPolicy, RelevantChangesFilter
from app.domain.models import ReadmeSettings

policy = PushTriggerPolicy(
    BotIdentity("DevGate", "devgate@devgate.local"), RelevantChangesFilter()
)


def _settings(**overrides) -> ReadmeSettings:
    values = {
        "service_id": uuid.uuid4(),
        "branch": "main",
        "enabled": True,
        "commit_marker": "[devgate-readme]",
        "trigger_mode": "every_push",
        "created_by": "admin",
        "updated_by": "admin",
    }
    values.update(overrides)
    return ReadmeSettings(**values)


def _payload(**overrides) -> ScmPushMessage:
    values = {
        "event_id": "e",
        "delivery_id": "d",
        "provider": "github",
        "integration_id": uuid.uuid4(),
        "repository": PushRepository(full_name="acme/payments-api"),
        "ref": "refs/heads/main",
        "branch": "main",
        "before": "0" * 40,
        "after": "a" * 40,
        "commits": [PushCommit(id="a" * 40, message="feat: x", modified=["src/app.py"])],
    }
    values.update(overrides)
    return ScmPushMessage(**values)


@pytest.mark.parametrize(
    ("settings", "payload", "reason"),
    [
        (_settings(), _payload(), None),
        (_settings(enabled=False), _payload(), "disabled"),
        (_settings(), _payload(branch="dev"), "other_branch"),
        (_settings(), _payload(after="0" * 40), "branch_deleted"),
        (_settings(last_commit_sha="a" * 40), _payload(), "own_commit"),
        (
            _settings(),
            _payload(pusher=PushActor(name="someone", email="DevGate@devgate.local")),
            "bot_actor",
        ),
        (_settings(trigger_mode="manual"), _payload(), "manual_only"),
        (
            _settings(trigger_mode="relevant_changes"),
            _payload(commits=[PushCommit(id="a", message="x", modified=["tests/test_x.py"])]),
            "no_relevant_changes",
        ),
        (_settings(trigger_mode="relevant_changes"), _payload(), None),
    ],
)
def test_skip_reason(settings, payload, reason) -> None:
    assert policy.skip_reason(settings, payload) == reason
