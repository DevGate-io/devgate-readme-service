"""Generation endpoints: manual runs, history, diffs and retries."""

from fastapi import APIRouter, Query, Response, status

from app.application.dto.generations import (
    CurrentReadmeResponse,
    GenerationAccepted,
    GenerationEventResponse,
    GenerationRequest,
    GenerationResponse,
    GenerationSummary,
)
from app.domain.models import ReadmeGeneration
from app.presentation.api.dependencies import (
    AdminDep,
    AuthDep,
    GenerationQueriesDep,
    ManualGenerationsDep,
    UnitOfWorkDep,
    current_actor,
    parse_uuid,
)

router = APIRouter()


def _accepted(generation: ReadmeGeneration) -> GenerationAccepted:
    return GenerationAccepted(
        generation_id=generation.id,
        status=generation.execution.status,
        version=generation.version,
    )


@router.get("/services/{service_id}/readme", response_model=CurrentReadmeResponse)
async def get_current_readme_endpoint(
    queries: GenerationQueriesDep, service_id: str, uow: UnitOfWorkDep, _user: AuthDep
) -> CurrentReadmeResponse:
    return await queries.current_readme(uow, parse_uuid(service_id, "serviceId"))


@router.get(
    "/services/{service_id}/generations",
    response_model=list[GenerationSummary],
)
async def list_generations_endpoint(
    queries: GenerationQueriesDep,
    service_id: str,
    uow: UnitOfWorkDep,
    _user: AuthDep,
    response: Response,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[GenerationSummary]:
    parsed_id = parse_uuid(service_id, "serviceId")
    response.headers["X-Total-Count"] = str(await queries.count_generations(uow, parsed_id))
    return await queries.list_generations(uow, parsed_id, limit=limit, offset=offset)


@router.get("/generations/{generation_id}", response_model=GenerationResponse)
async def get_generation_endpoint(
    queries: GenerationQueriesDep, generation_id: str, uow: UnitOfWorkDep, _user: AuthDep
) -> GenerationResponse:
    return await queries.get(uow, parse_uuid(generation_id, "generationId"))


@router.get("/generations/{generation_id}/diff")
async def get_generation_diff_endpoint(
    queries: GenerationQueriesDep, generation_id: str, uow: UnitOfWorkDep, _user: AuthDep
) -> Response:
    diff = await queries.diff(uow, parse_uuid(generation_id, "generationId"))
    return Response(content=diff, media_type="text/plain; charset=utf-8")


@router.get(
    "/generations/{generation_id}/events",
    response_model=list[GenerationEventResponse],
)
async def get_generation_events_endpoint(
    queries: GenerationQueriesDep,
    generation_id: str,
    uow: UnitOfWorkDep,
    _user: AuthDep,
    limit: int = Query(default=200, ge=1, le=500),
) -> list[GenerationEventResponse]:
    return await queries.events(uow, parse_uuid(generation_id, "generationId"), limit=limit)


@router.post(
    "/services/{service_id}/generate",
    response_model=GenerationAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def generate_now_endpoint(
    generations: ManualGenerationsDep,
    service_id: str,
    body: GenerationRequest,
    uow: UnitOfWorkDep,
    user: AuthDep,
) -> GenerationAccepted:
    generation = await generations.start(
        uow,
        parse_uuid(service_id, "serviceId"),
        body,
        actor=current_actor(user),
        role=user.role,
    )
    return _accepted(generation)


@router.post("/generations/{generation_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_generation_endpoint(
    generations: ManualGenerationsDep, generation_id: str, uow: UnitOfWorkDep, user: AuthDep
) -> Response:
    await generations.cancel(
        uow, parse_uuid(generation_id, "generationId"), actor=current_actor(user), role=user.role
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/generations/{generation_id}/retry",
    response_model=GenerationAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
async def retry_generation_endpoint(
    generations: ManualGenerationsDep,
    generation_id: str,
    uow: UnitOfWorkDep,
    user: AdminDep,
) -> GenerationAccepted:
    generation = await generations.retry(
        uow, parse_uuid(generation_id, "generationId"), actor=current_actor(user)
    )
    return _accepted(generation)
