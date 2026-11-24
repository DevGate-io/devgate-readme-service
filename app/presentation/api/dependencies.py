"""FastAPI dependencies: container, unit of work, authentication and RBAC."""

import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.application.ports import UnitOfWork
from app.application.services.generation import (
    GenerationQueryService,
    ManualGenerationService,
)
from app.application.services.metrics import MetricsService
from app.application.services.provider_service import ProviderService
from app.application.services.push import PushEventQueryService
from app.application.services.review_service import ReviewService
from app.application.services.settings_service import SettingsService
from app.application.services.template_service import TemplateService
from app.container import Container, get_container
from app.domain.constants import REVIEWER_ROLES
from app.domain.errors import AuthenticationError, BadRequestError, ForbiddenError
from app.infrastructure.security import AuthenticatedUser

_bearer = HTTPBearer(auto_error=False)


async def provide_container() -> Container:
    """Override in tests: ``app.dependency_overrides[provide_container]``."""
    return get_container()


ContainerDep = Annotated[Container, Depends(provide_container)]


async def get_uow(container: ContainerDep) -> AsyncIterator[UnitOfWork]:
    async with container.uow_factory() as uow:
        yield uow


UnitOfWorkDep = Annotated[UnitOfWork, Depends(get_uow)]


async def require_auth(request: Request, container: ContainerDep) -> AuthenticatedUser:
    credentials: HTTPAuthorizationCredentials | None = await _bearer(request)
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError(401, "Missing Authorization header")
    return container.token_decoder.decode(credentials.credentials)


async def require_admin(
    user: Annotated[AuthenticatedUser, Depends(require_auth)],
) -> AuthenticatedUser:
    if user.role != "ADMIN":
        raise ForbiddenError("ADMIN role required")
    return user


async def require_reviewer(
    user: Annotated[AuthenticatedUser, Depends(require_auth)],
) -> AuthenticatedUser:
    if user.role not in REVIEWER_ROLES:
        raise ForbiddenError("reviewer role required")
    return user


AuthDep = Annotated[AuthenticatedUser, Depends(require_auth)]
AdminDep = Annotated[AuthenticatedUser, Depends(require_admin)]
ReviewerDep = Annotated[AuthenticatedUser, Depends(require_reviewer)]


# Services come from the process-wide container; routers receive them as parameters.
def _settings_service(container: ContainerDep) -> SettingsService:
    return container.settings_service


def _template_service(container: ContainerDep) -> TemplateService:
    return container.template_service


def _provider_service(container: ContainerDep) -> ProviderService:
    return container.provider_service


def _push_event_queries(container: ContainerDep) -> PushEventQueryService:
    return container.push_event_queries


def _review_service(container: ContainerDep) -> ReviewService:
    return container.review_service


def _generation_queries(container: ContainerDep) -> GenerationQueryService:
    return container.generation_queries


def _manual_generations(container: ContainerDep) -> ManualGenerationService:
    return container.manual_generations


def _metrics_service(container: ContainerDep) -> MetricsService:
    return container.metrics_service


SettingsServiceDep = Annotated[SettingsService, Depends(_settings_service)]
TemplateServiceDep = Annotated[TemplateService, Depends(_template_service)]
ProviderServiceDep = Annotated[ProviderService, Depends(_provider_service)]
PushEventQueriesDep = Annotated[PushEventQueryService, Depends(_push_event_queries)]
ReviewServiceDep = Annotated[ReviewService, Depends(_review_service)]
GenerationQueriesDep = Annotated[GenerationQueryService, Depends(_generation_queries)]
ManualGenerationsDep = Annotated[ManualGenerationService, Depends(_manual_generations)]
MetricsServiceDep = Annotated[MetricsService, Depends(_metrics_service)]


def current_actor(user: AuthenticatedUser) -> str:
    return user.user_id or user.sub


def parse_uuid(value: str, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError) as exc:
        raise BadRequestError(f"invalid {field}") from exc
