"""Entity → DTO mappers (application boundary)."""

import uuid
from collections.abc import Iterable
from typing import cast

from app.application.dto.generations import (
    CurrentReadmeResponse,
    GenerationEventResponse,
    GenerationResponse,
    GenerationSummary,
)
from app.application.dto.providers import ProviderResponse, ProviderSummary
from app.application.dto.push_events import PushEventResponse, PushEventTargetResponse
from app.application.dto.settings import SettingsResponse
from app.application.dto.templates import TemplateResponse, TemplateSummary
from app.domain.constants import (
    DEFAULT_BRANCH,
    DEFAULT_COMMIT_MARKER,
    DEFAULT_COOLDOWN_SECONDS,
    DEFAULT_OUTPUT_PATH,
)
from app.domain.enums import GenerationEventLevel
from app.domain.models import (
    GenerationEvent,
    LlmProvider,
    PushEvent,
    PushEventTarget,
    ReadmeGeneration,
    ReadmeSettings,
    ReadmeTemplate,
)


def template_response(row: ReadmeTemplate) -> TemplateResponse:
    return TemplateResponse(
        id=row.id,
        name=row.name,
        description=row.description,
        content=row.content,
        required_sections=list(row.required_sections or []),
        language=row.language,
        is_default=row.is_default,
        is_active=row.is_active,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def template_summary(row: ReadmeTemplate | None) -> TemplateSummary | None:
    if row is None:
        return None
    return TemplateSummary(
        id=row.id,
        name=row.name,
        is_default=row.is_default,
        language=row.language,
    )


def provider_summary(row: LlmProvider | None) -> ProviderSummary | None:
    if row is None:
        return None
    return ProviderSummary(
        id=row.id,
        name=row.name,
        kind=row.kind,
        model=row.model,
        models=row.available_models,
        is_default=row.is_default,
        has_api_key=bool(row.api_key_encrypted),
    )


def provider_response(row: LlmProvider, *, api_key_masked: str | None) -> ProviderResponse:
    return ProviderResponse(
        id=row.id,
        name=row.name,
        kind=row.kind,
        base_url=row.base_url,
        model=row.model,
        models=row.available_models,
        api_key_masked=api_key_masked,
        api_key_header=row.api_key_header,
        chat_path=row.chat_path,
        is_default=row.is_default,
        is_active=row.is_active,
        has_api_key=bool(row.api_key_encrypted),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def generation_summary(row: ReadmeGeneration) -> GenerationSummary:
    return GenerationSummary(
        id=row.id,
        version=row.version,
        trigger=row.execution.trigger,
        status=row.execution.status,
        review_status=row.review.status,
        commit_status=row.commit.status,
        commit_sha=row.commit.sha,
        commit_url=row.commit.url,
        created_at=row.created_at,
    )


def generation_response(row: ReadmeGeneration) -> GenerationResponse:
    provider = None
    if row.llm is not None and (row.llm.kind or row.llm.provider_id):
        provider = {
            "providerId": str(row.llm.provider_id) if row.llm.provider_id else None,
            "kind": row.llm.kind,
            "model": row.llm.model,
        }
    document = row.document
    return GenerationResponse(
        created_by=row.created_by,
        id=row.id,
        service_id=row.service_id,
        branch=row.branch,
        version=row.version,
        status=row.execution.status,
        trigger=row.execution.trigger,
        provider=provider,
        content=document.content if document is not None else None,
        original_content=document.original_content if document is not None else None,
        diff=document.diff if document is not None else None,
        review_status=row.review.status,
        reviewed_by=row.review.reviewed_by,
        reviewed_at=row.review.reviewed_at,
        review_comment=row.review.comment,
        edited_by=row.review.edited_by,
        edited_at=row.review.edited_at,
        commit_status=row.commit.status,
        commit_sha=row.commit.sha,
        commit_url=row.commit.url,
        source_sha=row.execution.source_sha,
        skip_reason=row.execution.skip_reason,
        error=row.execution.error,
        sources=row.sources,
        created_at=row.created_at,
        started_at=row.execution.started_at,
        finished_at=row.execution.finished_at,
    )


def generation_event_response(row: GenerationEvent) -> GenerationEventResponse:
    return GenerationEventResponse(
        id=row.id,
        created_at=row.created_at,
        level=cast(GenerationEventLevel, row.level),
        code=row.code,
        stage=row.stage,
        message=row.message,
        details=row.details,
    )


def current_readme_response(service_id: uuid.UUID, row: ReadmeGeneration) -> CurrentReadmeResponse:
    return CurrentReadmeResponse(
        service_id=service_id,
        generation_id=row.id,
        version=row.version,
        content=row.document.content or "" if row.document is not None else "",
        commit_status=row.commit.status,
        commit_sha=row.commit.sha,
        commit_url=row.commit.url,
        updated_at=row.execution.finished_at or row.created_at,
    )


def settings_response(
    row: ReadmeSettings,
    *,
    template: ReadmeTemplate | None,
    provider: LlmProvider | None,
    last_generation: ReadmeGeneration | None,
) -> SettingsResponse:
    return SettingsResponse(
        service_id=row.service_id,
        configured=row.has_repository_target,
        enabled=row.enabled,
        integration_id=row.integration_id,
        repo_full_name=row.repo_full_name,
        branch=row.branch,
        output_path=row.output_path,
        review_required=row.review_required,
        auto_commit=row.auto_commit,
        commit_mode=row.commit_mode,
        commit_marker=row.commit_marker,
        skip_ci=row.skip_ci,
        trigger_mode=row.trigger_mode,
        cooldown_seconds=row.cooldown_seconds,
        template=template_summary(template),
        provider=provider_summary(provider),
        model=row.model,
        last_generation=generation_summary(last_generation) if last_generation else None,
        last_generated_at=row.last_generated_at,
    )


def empty_settings_response(service_id: uuid.UUID) -> SettingsResponse:
    return SettingsResponse(
        service_id=service_id,
        configured=False,
        enabled=False,
        branch=DEFAULT_BRANCH,
        output_path=DEFAULT_OUTPUT_PATH,
        review_required=True,
        auto_commit=True,
        commit_mode="direct",
        commit_marker=DEFAULT_COMMIT_MARKER,
        skip_ci=True,
        trigger_mode="every_push",
        cooldown_seconds=DEFAULT_COOLDOWN_SECONDS,
    )


def push_event_response(event: PushEvent, targets: Iterable[PushEventTarget]) -> PushEventResponse:
    return PushEventResponse(
        id=event.id,
        delivery_id=event.delivery_id,
        integration_id=event.integration_id,
        repo_full_name=event.repo_full_name,
        ref=event.ref,
        branch=event.branch,
        before_sha=event.before_sha,
        after_sha=event.after_sha,
        pusher=event.pusher,
        sender=event.sender,
        created_at=event.created_at,
        targets=[
            PushEventTargetResponse(
                service_id=target.service_id,
                settings_id=target.settings_id,
                status=target.status,
                reason=target.reason,
                generation_id=target.generation_id,
            )
            for target in targets
        ],
    )
