"""Application DTOs split by aggregate."""

from app.core.dto.common import ApiModel
from app.core.dto.generations import (
    CurrentReadmeResponse,
    GenerationAccepted,
    GenerationRequest,
    GenerationResponse,
    GenerationSummary,
    ReviewContentUpdate,
    ReviewDecision,
)
from app.core.dto.providers import (
    ProviderCreate,
    ProviderResponse,
    ProviderSummary,
    ProviderTestResponse,
    ProviderUpdate,
)
from app.core.dto.push_events import PushEventResponse, PushEventTargetResponse
from app.core.dto.scm import PushActor, PushCommit, PushRepository, ScmPushMessage
from app.core.dto.settings import SettingsResponse, SettingsUpsert
from app.core.dto.templates import (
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
