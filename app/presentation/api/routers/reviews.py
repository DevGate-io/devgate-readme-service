"""Human review endpoints: edit content, approve (commit) and reject."""

from fastapi import APIRouter

from app.application.dto.generations import (
    GenerationResponse,
    ReviewContentUpdate,
    ReviewDecision,
)
from app.presentation.api.dependencies import (
    ReviewerDep,
    ReviewServiceDep,
    SessionDep,
    current_actor,
    parse_uuid,
)

router = APIRouter()


@router.patch(
    "/generations/{generation_id}/content",
    response_model=GenerationResponse,
)
async def update_generation_content_endpoint(
    review_service: ReviewServiceDep,
    generation_id: str,
    body: ReviewContentUpdate,
    session: SessionDep,
    user: ReviewerDep,
) -> GenerationResponse:
    generation = await review_service.get_generation(
        session, parse_uuid(generation_id, "generationId")
    )
    return await review_service.update_content(
        session, generation, body, actor=current_actor(user)
    )


@router.post(
    "/generations/{generation_id}/approve",
    response_model=GenerationResponse,
)
async def approve_generation_endpoint(
    review_service: ReviewServiceDep,
    generation_id: str,
    body: ReviewDecision,
    session: SessionDep,
    user: ReviewerDep,
) -> GenerationResponse:
    generation = await review_service.get_generation(
        session, parse_uuid(generation_id, "generationId")
    )
    return await review_service.approve_generation(
        session,
        generation,
        actor=current_actor(user),
        comment=body.comment,
    )


@router.post(
    "/generations/{generation_id}/reject",
    response_model=GenerationResponse,
)
async def reject_generation_endpoint(
    review_service: ReviewServiceDep,
    generation_id: str,
    body: ReviewDecision,
    session: SessionDep,
    user: ReviewerDep,
) -> GenerationResponse:
    generation = await review_service.get_generation(
        session, parse_uuid(generation_id, "generationId")
    )
    return await review_service.reject_generation(
        session,
        generation,
        actor=current_actor(user),
        comment=body.comment,
    )


@router.post(
    "/generations/{generation_id}/commit",
    response_model=GenerationResponse,
    deprecated=True,
)
async def commit_generation_endpoint(
    review_service: ReviewServiceDep,
    generation_id: str,
    session: SessionDep,
    user: ReviewerDep,
    body: ReviewDecision | None = None,
) -> GenerationResponse:
    """Backward-compatible alias for approve; review is still enforced."""
    generation = await review_service.get_generation(
        session, parse_uuid(generation_id, "generationId")
    )
    return await review_service.approve_generation(
        session,
        generation,
        actor=current_actor(user),
        comment=body.comment if body is not None else None,
    )
