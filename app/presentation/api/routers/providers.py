"""LLM provider endpoints."""

from fastapi import APIRouter, Query, Response, status

from app.application.dto.providers import (
    ProviderCreate,
    ProviderDiscovery,
    ProviderResponse,
    ProviderTestResponse,
    ProviderUpdate,
)
from app.presentation.api.dependencies import (
    AdminDep,
    ProviderServiceDep,
    UnitOfWorkDep,
    parse_uuid,
)

router = APIRouter()


@router.get("/llm/providers", response_model=list[ProviderResponse])
async def list_providers_endpoint(
    provider_service: ProviderServiceDep,
    uow: UnitOfWorkDep,
    _user: AdminDep,
    include_inactive: bool = Query(default=False),
) -> list[ProviderResponse]:
    return await provider_service.list_providers(uow, include_inactive=include_inactive)


@router.post("/llm/providers/discover-models", response_model=list[str])
async def discover_provider_models_endpoint(
    provider_service: ProviderServiceDep,
    body: ProviderDiscovery,
    uow: UnitOfWorkDep,
    _user: AdminDep,
) -> list[str]:
    return await provider_service.discover_models(uow, body)


@router.get("/llm/providers/{provider_id}", response_model=ProviderResponse)
async def get_provider_endpoint(
    provider_service: ProviderServiceDep, provider_id: str, uow: UnitOfWorkDep, _user: AdminDep
) -> ProviderResponse:
    return await provider_service.get_provider(uow, parse_uuid(provider_id, "providerId"))


@router.post(
    "/llm/providers",
    response_model=ProviderResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_provider_endpoint(
    provider_service: ProviderServiceDep,
    body: ProviderCreate,
    uow: UnitOfWorkDep,
    _user: AdminDep,
) -> ProviderResponse:
    return await provider_service.create_provider(uow, body)


@router.put("/llm/providers/{provider_id}", response_model=ProviderResponse)
@router.patch("/llm/providers/{provider_id}", response_model=ProviderResponse)
async def update_provider_endpoint(
    provider_service: ProviderServiceDep,
    provider_id: str,
    body: ProviderUpdate,
    uow: UnitOfWorkDep,
    _user: AdminDep,
) -> ProviderResponse:
    return await provider_service.update_provider(uow, parse_uuid(provider_id, "providerId"), body)


@router.delete("/llm/providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider_endpoint(
    provider_service: ProviderServiceDep, provider_id: str, uow: UnitOfWorkDep, _user: AdminDep
) -> Response:
    await provider_service.delete_provider(uow, parse_uuid(provider_id, "providerId"))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/llm/providers/{provider_id}/test",
    response_model=ProviderTestResponse,
)
async def test_provider_endpoint(
    provider_service: ProviderServiceDep, provider_id: str, uow: UnitOfWorkDep, _user: AdminDep
) -> ProviderTestResponse:
    return await provider_service.check_connection(uow, parse_uuid(provider_id, "providerId"))
