"""SCM push-event debug endpoints (admin only)."""

import uuid

from fastapi import APIRouter, Query

from app.application.dto.push_events import PushEventResponse
from app.presentation.api.dependencies import (
    AdminDep,
    PushEventQueriesDep,
    UnitOfWorkDep,
    parse_uuid,
)

router = APIRouter()


@router.get("/push-events", response_model=list[PushEventResponse])
async def list_push_events_endpoint(
    queries: PushEventQueriesDep,
    uow: UnitOfWorkDep,
    _user: AdminDep,
    repo: str | None = Query(default=None, max_length=255),
    service_id: str | None = Query(default=None, alias="serviceId"),
    target_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[PushEventResponse]:
    parsed_service_id: uuid.UUID | None = (
        parse_uuid(service_id, "serviceId") if service_id else None
    )
    return await queries.list_events(
        uow,
        repo=repo,
        service_id=parsed_service_id,
        target_status=target_status,
        limit=limit,
        offset=offset,
    )
