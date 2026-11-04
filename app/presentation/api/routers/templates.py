"""README template endpoints."""

from typing import Any

from fastapi import APIRouter, Query, Response, status

from app.application.dto.templates import (
    TemplateCreate,
    TemplateResponse,
    TemplateUpdate,
    TemplateValidateRequest,
)
from app.domain.errors import ForbiddenError
from app.presentation.api.dependencies import (
    AdminDep,
    AuthDep,
    SessionDep,
    TemplateServiceDep,
    current_actor,
    parse_uuid,
)

router = APIRouter()


@router.get("/templates", response_model=list[TemplateResponse])
async def list_templates_endpoint(
    template_service: TemplateServiceDep,
    session: SessionDep,
    user: AuthDep,
    include_inactive: bool = Query(default=False),
) -> list[TemplateResponse]:
    if include_inactive and user.role != "ADMIN":
        raise ForbiddenError("admin role required")
    return await template_service.list_templates(session, include_inactive=include_inactive)


@router.get("/templates/{template_id}", response_model=TemplateResponse)
async def get_template_endpoint(
    template_service: TemplateServiceDep, template_id: str, session: SessionDep, _user: AuthDep
) -> TemplateResponse:
    return await template_service.get_template(session, parse_uuid(template_id, "templateId"))


@router.post(
    "/templates",
    response_model=TemplateResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_template_endpoint(
    template_service: TemplateServiceDep, body: TemplateCreate, session: SessionDep, user: AdminDep
) -> TemplateResponse:
    return await template_service.create_template(session, body, actor=current_actor(user))


@router.put("/templates/{template_id}", response_model=TemplateResponse)
@router.patch("/templates/{template_id}", response_model=TemplateResponse)
async def update_template_endpoint(
    template_service: TemplateServiceDep,
    template_id: str,
    body: TemplateUpdate,
    session: SessionDep,
    user: AdminDep,
) -> TemplateResponse:
    return await template_service.update_template(
        session,
        parse_uuid(template_id, "templateId"),
        body,
        actor=current_actor(user),
    )


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template_endpoint(
    template_service: TemplateServiceDep, template_id: str, session: SessionDep, user: AdminDep
) -> Response:
    await template_service.delete_template(
        session, parse_uuid(template_id, "templateId"), actor=current_actor(user)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/templates/validate")
async def validate_template_endpoint(
    template_service: TemplateServiceDep, body: TemplateValidateRequest, _user: AdminDep
) -> dict[str, Any]:
    template_service.validate_content(body.content)
    return {"valid": True}
