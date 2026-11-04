"""Entity → DTO mappers (application boundary)."""

from app.application.dto.generations import GenerationResponse, GenerationSummary
from app.application.dto.providers import ProviderResponse, ProviderSummary
from app.application.dto.templates import TemplateResponse, TemplateSummary
from app.domain.errors import CryptoNotConfigured
from app.domain.models import LlmProvider, ReadmeGeneration, ReadmeTemplate
from app.infrastructure.security.crypto import decrypt_secret, mask_secret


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


def provider_mask(row: LlmProvider) -> str | None:
    if not row.api_key_encrypted:
        return None
    try:
        return mask_secret(decrypt_secret(row.api_key_encrypted))
    except (CryptoNotConfigured, ValueError):
        return "****"


def provider_summary(row: LlmProvider | None) -> ProviderSummary | None:
    if row is None:
        return None
    return ProviderSummary(
        id=row.id,
        name=row.name,
        kind=row.kind,
        model=row.model,
        is_default=row.is_default,
        has_api_key=bool(row.api_key_encrypted),
    )


def provider_response(row: LlmProvider) -> ProviderResponse:
    return ProviderResponse(
        id=row.id,
        name=row.name,
        kind=row.kind,
        base_url=row.base_url,
        model=row.model,
        api_key_masked=provider_mask(row),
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
