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
    UnitOfWorkDep,
    current_actor,
    parse_uuid,
)

router = APIRouter()


@router.patch(
    "/generations/{generation_id}/content",
    response_model=GenerationResponse,
)
async def update_generation_content_endpoint(
    reviews: ReviewServiceDep,
    generation_id: str,
    body: ReviewContentUpdate,
    uow: UnitOfWorkDep,
    user: ReviewerDep,
) -> GenerationResponse:
    return await reviews.update_content(
        uow, parse_uuid(generation_id, "generationId"), body, actor=current_actor(user)
    )


@router.post(
    "/generations/{generation_id}/approve",
    response_model=GenerationResponse,
)
async def approve_generation_endpoint(
    reviews: ReviewServiceDep,
    generation_id: str,
    body: ReviewDecision,
    uow: UnitOfWorkDep,
    user: ReviewerDep,
) -> GenerationResponse:
    return await reviews.approve(
        uow,
        parse_uuid(generation_id, "generationId"),
        actor=current_actor(user),
        comment=body.comment,
    )


@router.post(
    "/generations/{generation_id}/reject",
    response_model=GenerationResponse,
)
async def reject_generation_endpoint(
    reviews: ReviewServiceDep,
    generation_id: str,
    body: ReviewDecision,
    uow: UnitOfWorkDep,
    user: ReviewerDep,
) -> GenerationResponse:
    return await reviews.reject(
        uow,
        parse_uuid(generation_id, "generationId"),
        actor=current_actor(user),
        comment=body.comment,
    )


@router.post(
    "/generations/{generation_id}/commit",
    response_model=GenerationResponse,
    deprecated=True,
)
async def commit_generation_endpoint(
    reviews: ReviewServiceDep,
    generation_id: str,
    uow: UnitOfWorkDep,
    user: ReviewerDep,
    body: ReviewDecision | None = None,
) -> GenerationResponse:
    """Backward-compatible alias for approve; review is still enforced."""
    return await reviews.approve(
        uow,
        parse_uuid(generation_id, "generationId"),
        actor=current_actor(user),
        comment=body.comment if body is not None else None,
    )
