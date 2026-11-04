"""LLM provider endpoints."""

from fastapi import APIRouter, Query, Response, status

from app.application.dto.providers import (
    ProviderCreate,
    ProviderResponse,
    ProviderTestResponse,
    ProviderUpdate,
)
from app.presentation.api.dependencies import AdminDep, ProviderServiceDep, SessionDep, parse_uuid

router = APIRouter()


@router.get("/llm/providers", response_model=list[ProviderResponse])
async def list_providers_endpoint(
    provider_service: ProviderServiceDep,
    session: SessionDep,
    _user: AdminDep,
    include_inactive: bool = Query(default=False),
) -> list[ProviderResponse]:
    return await provider_service.list_providers(session, include_inactive=include_inactive)


@router.get("/llm/providers/{provider_id}", response_model=ProviderResponse)
async def get_provider_endpoint(
    provider_service: ProviderServiceDep, provider_id: str, session: SessionDep, _user: AdminDep
) -> ProviderResponse:
    return await provider_service.get_provider(session, parse_uuid(provider_id, "providerId"))


@router.post(
    "/llm/providers",
    response_model=ProviderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_provider_endpoint(
    provider_service: ProviderServiceDep,
    body: ProviderCreate,
    session: SessionDep,
    _user: AdminDep,
) -> ProviderResponse:
    return await provider_service.create_provider(session, body)


@router.put("/llm/providers/{provider_id}", response_model=ProviderResponse)
@router.patch("/llm/providers/{provider_id}", response_model=ProviderResponse)
async def update_provider_endpoint(
    provider_service: ProviderServiceDep,
    provider_id: str,
    body: ProviderUpdate,
    session: SessionDep,
    _user: AdminDep,
) -> ProviderResponse:
    return await provider_service.update_provider(
        session, parse_uuid(provider_id, "providerId"), body
    )


@router.delete("/llm/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider_endpoint(
    provider_service: ProviderServiceDep, provider_id: str, session: SessionDep, _user: AdminDep
) -> Response:
    await provider_service.delete_provider(session, parse_uuid(provider_id, "providerId"))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/llm/providers/{provider_id}/test",
    response_model=ProviderTestResponse,
)
async def test_provider_endpoint(
    provider_service: ProviderServiceDep, provider_id: str, session: SessionDep, _user: AdminDep
) -> ProviderTestResponse:
    return await provider_service.check_connection(session, parse_uuid(provider_id, "providerId"))
