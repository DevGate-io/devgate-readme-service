"""FastAPI dependencies: authentication, RBAC and request-scoped resources."""

import uuid
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.services.generation_service import GenerationService
from app.application.services.provider_service import ProviderService
from app.application.services.push_service import PushService
from app.application.services.review_service import ReviewService
from app.application.services.settings_service import SettingsService
from app.application.services.template_service import TemplateService
from app.container import get_container
from app.domain.constants import REVIEWER_ROLES
from app.domain.errors import AuthenticationError, BadRequestError, ForbiddenError
from app.infrastructure.persistence.database import get_session
from app.infrastructure.security.jwt import AuthenticatedUser, decode_access_token

_bearer = HTTPBearer(auto_error=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def require_auth(request: Request) -> AuthenticatedUser:
    credentials: HTTPAuthorizationCredentials | None = await _bearer(request)
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError(401, "Missing Authorization header")
    return decode_access_token(credentials.credentials)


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
def get_settings_service() -> SettingsService:
    return get_container().settings_service


def get_template_service() -> TemplateService:
    return get_container().template_service


def get_provider_service() -> ProviderService:
    return get_container().provider_service


def get_push_service() -> PushService:
    return get_container().push_service


def get_review_service() -> ReviewService:
    return get_container().review_service


def get_generation_service() -> GenerationService:
    return get_container().generation_service


SettingsServiceDep = Annotated[SettingsService, Depends(get_settings_service)]
TemplateServiceDep = Annotated[TemplateService, Depends(get_template_service)]
ProviderServiceDep = Annotated[ProviderService, Depends(get_provider_service)]
PushServiceDep = Annotated[PushService, Depends(get_push_service)]
ReviewServiceDep = Annotated[ReviewService, Depends(get_review_service)]
GenerationServiceDep = Annotated[GenerationService, Depends(get_generation_service)]


def current_actor(user: AuthenticatedUser) -> str:
    return user.user_id or user.sub


def parse_uuid(value: str, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except (ValueError, TypeError) as exc:
        raise BadRequestError(f"invalid {field}") from exc
