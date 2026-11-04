"""Settings endpoints."""

from fastapi import APIRouter

from app.application.dto.settings import SettingsResponse, SettingsUpsert
from app.presentation.api.dependencies import (
    AdminDep,
    AuthDep,
    SessionDep,
    SettingsServiceDep,
    current_actor,
    parse_uuid,
)

router = APIRouter()


@router.get("/services/{service_id}/settings", response_model=SettingsResponse)
async def get_settings_endpoint(
    settings_service: SettingsServiceDep,
    service_id: str,
    session: SessionDep,
    _user: AuthDep,
) -> SettingsResponse:
    return await settings_service.get_settings(session, parse_uuid(service_id, "serviceId"))


@router.put("/services/{service_id}/settings", response_model=SettingsResponse)
async def upsert_settings_endpoint(
    settings_service: SettingsServiceDep,
    service_id: str,
    body: SettingsUpsert,
    session: SessionDep,
    user: AdminDep,
) -> SettingsResponse:
    return await settings_service.upsert_settings(
        session,
        parse_uuid(service_id, "serviceId"),
        body,
        actor=current_actor(user),
    )
