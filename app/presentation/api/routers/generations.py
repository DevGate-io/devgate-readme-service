"""Generation endpoints: manual runs, history, diffs and retries."""

from fastapi import APIRouter, Query, Response, status

from app.application.dto.generations import (
    CurrentReadmeResponse,
    GenerationAccepted,
    GenerationRequest,
    GenerationResponse,
    GenerationSummary,
)
from app.application.mappers import generation_response
from app.domain.errors import NotFoundError
from app.presentation.api.dependencies import (
    AdminDep,
    AuthDep,
    GenerationServiceDep,
    SessionDep,
    current_actor,
    parse_uuid,
)

router = APIRouter()


@router.get("/services/{service_id}/readme", response_model=CurrentReadmeResponse)
async def get_current_readme_endpoint(
    generation_service: GenerationServiceDep, service_id: str, session: SessionDep, _user: AuthDep
) -> CurrentReadmeResponse:
    sid = parse_uuid(service_id, "serviceId")
    row = await generation_service.latest_readme(session, sid)
    if row is None:
        raise NotFoundError("README has not been generated yet")
    return CurrentReadmeResponse(
        service_id=sid,
        generation_id=row.id,
        version=row.version,
        content=row.document.content if row.document is not None else "",
        commit_status=row.commit.status,
        commit_sha=row.commit.sha,
        commit_url=row.commit.url,
        updated_at=row.execution.finished_at or row.created_at,
    )


@router.get(
    "/services/{service_id}/generations",
    response_model=list[GenerationSummary],
)
async def list_generations_endpoint(
    generation_service: GenerationServiceDep,
    service_id: str,
    session: SessionDep,
    _user: AuthDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[GenerationSummary]:
    return await generation_service.list_generations(
        session,
        parse_uuid(service_id, "serviceId"),
        limit=limit,
        offset=offset,
    )


@router.get("/generations/{generation_id}", response_model=GenerationResponse)
async def get_generation_endpoint(
    generation_service: GenerationServiceDep,
    generation_id: str,
    session: SessionDep,
    _user: AuthDep,
) -> GenerationResponse:
    row = await generation_service.get_generation_by_id(
        session, parse_uuid(generation_id, "generationId")
    )
    return generation_response(row)


@router.get("/generations/{generation_id}/diff")
async def get_generation_diff_endpoint(
    generation_service: GenerationServiceDep,
    generation_id: str,
    session: SessionDep,
    _user: AuthDep,
) -> Response:
    row = await generation_service.get_generation_by_id(
        session, parse_uuid(generation_id, "generationId")
    )
    return Response(
        content=row.document.diff if row.document is not None else "",
        media_type="text/plain; charset=utf-8",
    )


@router.post(
    "/services/{service_id}/generate",
    response_model=GenerationAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def generate_now_endpoint(
    generation_service: GenerationServiceDep,
    service_id: str,
    body: GenerationRequest,
    session: SessionDep,
    user: AuthDep,
) -> GenerationAccepted:
    generation = await generation_service.start_manual_generation(
        session,
        parse_uuid(service_id, "serviceId"),
        body,
        actor=current_actor(user),
        role=user.role,
    )
    return GenerationAccepted(
        generation_id=generation.id,
        status=generation.execution.status,
        version=generation.version,
    )


@router.post(
    "/generations/{generation_id}/retry",
    response_model=GenerationAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_generation_endpoint(
    generation_service: GenerationServiceDep,
    generation_id: str,
    session: SessionDep,
    user: AdminDep,
) -> GenerationAccepted:
    generation = await generation_service.get_generation_by_id(
        session, parse_uuid(generation_id, "generationId")
    )
    new_generation = await generation_service.retry_and_dispatch(
        session, generation, actor=current_actor(user)
    )
    return GenerationAccepted(
        generation_id=new_generation.id,
        status=new_generation.execution.status,
        version=new_generation.version,
    )
