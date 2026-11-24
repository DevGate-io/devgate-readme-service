"""Whether an SCM push should trigger a README generation for a settings row."""

import re
from dataclasses import dataclass

from app.application.dto.scm import PushActor, ScmPushMessage
from app.domain.models import ReadmeSettings


@dataclass(frozen=True, slots=True)
class BotIdentity:
    """Commit author used by readme-service; pushes by it must not loop back."""

    name: str
    email: str

    def matches(self, actor: PushActor | None) -> bool:
        if actor is None:
            return False
        if actor.email and actor.email.lower() == self.email.lower():
            return True
        return bool(actor.name and actor.name.lower() == self.name.lower())


class RelevantChangesFilter:
    """``trigger_mode=relevant_changes``: manifests, docs, sources, CI and env templates."""

    PATTERNS = (
        re.compile(r"(^|/)readme[^/]*\.md$", re.IGNORECASE),
        re.compile(
            r"(^|/)(pyproject\.toml|package\.json|requirements[^/]*\.txt|go\.mod|Cargo\.toml|"
            r"pom\.xml|build\.gradle(\.kts)?|settings\.gradle(\.kts)?|Makefile|Dockerfile|"
            r"docker-compose[^/]*|compose[^/]*|openapi[^/]*|swagger[^/]*|mkdocs\.yml)$",
            re.IGNORECASE,
        ),
        re.compile(r"(^|/)\.env[^/]*$", re.IGNORECASE),
        re.compile(r"^docs/.*\.md$", re.IGNORECASE),
        re.compile(r"^(src|app|services)/", re.IGNORECASE),
        re.compile(r"^\.github/workflows/.*\.ya?ml$", re.IGNORECASE),
        re.compile(r"^\.gitlab-ci\.ya?ml$", re.IGNORECASE),
    )

    def matches(self, payload: ScmPushMessage) -> bool:
        for commit in payload.commits:
            for path in [*commit.added, *commit.modified, *commit.removed]:
                clean = path.replace("\\", "/")
                if any(pattern.search(clean) for pattern in self.PATTERNS):
                    return True
        return False


class PushTriggerPolicy:
    """Stateless skip rules; DB-dependent ones (in progress, cooldown) live in the planner."""

    def __init__(self, bot: BotIdentity, relevance: RelevantChangesFilter) -> None:
        self._bot = bot
        self._relevance = relevance

    def skip_reason(self, settings: ReadmeSettings, payload: ScmPushMessage) -> str | None:
        if not settings.enabled:
            return "disabled"
        if settings.branch != payload.branch:
            return "other_branch"
        if payload.deleted or not payload.after or set(payload.after) == {"0"}:
            return "branch_deleted"
        # Marker before ``last_commit_sha`` (plan §6.3): the webhook of our own commit can
        # arrive before ``last_commit_sha`` is stored, and it must read as ``bot_commit``.
        if self._has_marker(settings, payload):
            return "bot_commit"
        if settings.last_commit_sha and settings.last_commit_sha == payload.after:
            return "own_commit"
        if self._pushed_by_bot(payload):
            return "bot_actor"
        if settings.trigger_mode == "manual":
            return "manual_only"
        if settings.trigger_mode == "relevant_changes" and not self._relevance.matches(payload):
            return "no_relevant_changes"
        return None

    @staticmethod
    def _has_marker(settings: ReadmeSettings, payload: ScmPushMessage) -> bool:
        if not settings.commit_marker:
            return False
        head_message = payload.head_commit.message if payload.head_commit else ""
        messages = [head_message, *(commit.message for commit in payload.commits)]
        return any(settings.commit_marker in message for message in messages)

    def _pushed_by_bot(self, payload: ScmPushMessage) -> bool:
        actors = [payload.pusher, payload.sender, *(commit.author for commit in payload.commits)]
        return any(self._bot.matches(actor) for actor in actors)
