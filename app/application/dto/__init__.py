"""Application DTOs split by aggregate."""

from app.application.dto.common import ApiModel
from app.application.dto.generations import (
    CurrentReadmeResponse,
    GenerationAccepted,
    GenerationRequest,
    GenerationResponse,
    GenerationSummary,
    ReviewContentUpdate,
    ReviewDecision,
)
from app.application.dto.providers import (
    ProviderCreate,
    ProviderResponse,
    ProviderSummary,
    ProviderTestResponse,
    ProviderUpdate,
)
from app.application.dto.push_events import PushEventResponse, PushEventTargetResponse
from app.application.dto.scm import PushActor, PushCommit, PushRepository, ScmPushMessage
from app.application.dto.settings import SettingsResponse, SettingsUpsert
from app.application.dto.templates import (
    TemplateCreate,
    TemplateResponse,
    TemplateSummary,
    TemplateUpdate,
    TemplateValidateRequest,
)

__all__ = [
    "ApiModel",
    "CurrentReadmeResponse",
    "GenerationAccepted",
    "GenerationRequest",
    "GenerationResponse",
    "GenerationSummary",
    "ProviderCreate",
    "ProviderResponse",
    "ProviderSummary",
    "ProviderTestResponse",
    "ProviderUpdate",
    "PushActor",
    "PushCommit",
    "PushEventResponse",
    "PushEventTargetResponse",
    "PushRepository",
    "ReviewContentUpdate",
    "ReviewDecision",
    "ScmPushMessage",
    "SettingsResponse",
    "SettingsUpsert",
    "TemplateCreate",
    "TemplateResponse",
    "TemplateSummary",
    "TemplateUpdate",
    "TemplateValidateRequest",
]
