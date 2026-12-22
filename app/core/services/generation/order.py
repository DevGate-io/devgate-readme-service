"""What to generate: trigger, provenance and optional overrides."""

import uuid
from dataclasses import dataclass

from app.domain.constants import SYSTEM_ACTOR
from app.domain.models import ReadmeGeneration


@dataclass(frozen=True, slots=True)
class GenerationOrder:
    trigger: str
    created_by: str
    trigger_ref: str | None = None
    source_sha: str | None = None
    commit_requested: bool = False
    template_id: uuid.UUID | None = None
    provider_id: uuid.UUID | None = None
    model: str | None = None
    branch: str | None = None

    @classmethod
    def manual(
        cls,
        actor: str,
        *,
        commit: bool = False,
        template_id: uuid.UUID | None = None,
        provider_id: uuid.UUID | None = None,
        model: str | None = None,
        branch: str | None = None,
    ) -> "GenerationOrder":
        return cls(
            trigger="manual",
            created_by=actor,
            trigger_ref=actor,
            commit_requested=commit,
            template_id=template_id,
            provider_id=provider_id,
            model=model,
            branch=branch,
        )

    @classmethod
    def push(
        cls, *, source_sha: str, trigger_ref: str, commit_requested: bool
    ) -> "GenerationOrder":
        return cls(
            trigger="push",
            created_by=SYSTEM_ACTOR,
            trigger_ref=trigger_ref,
            source_sha=source_sha,
            commit_requested=commit_requested,
        )

    @classmethod
    def retry(
        cls, generation: ReadmeGeneration, *, actor: str, source_sha: str | None
    ) -> "GenerationOrder":
        return cls(
            trigger="retry",
            created_by=actor,
            trigger_ref=str(generation.id),
            source_sha=source_sha,
            commit_requested=generation.commit.requested,
            template_id=generation.requested_template_id,
            provider_id=generation.requested_provider_id,
            model=generation.requested_model,
            branch=generation.branch,
        )
