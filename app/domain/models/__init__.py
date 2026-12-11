"""Persistent domain entities, one aggregate per module."""

from app.domain.models.base import Base
from app.domain.models.generation import (
    GenerationCommit,
    GenerationDocument,
    GenerationExecution,
    GenerationLlmSnapshot,
    GenerationReview,
    GenerationTemplateSnapshot,
    ReadmeGeneration,
)
from app.domain.models.generation_event import GenerationEvent
from app.domain.models.llm_cache import LlmCache
from app.domain.models.provider import LlmProvider
from app.domain.models.push_event import PushEvent, PushEventTarget
from app.domain.models.settings import ReadmeSettings
from app.domain.models.template import ReadmeTemplate

__all__ = [
    "Base",
    "GenerationCommit",
    "GenerationDocument",
    "GenerationEvent",
    "GenerationExecution",
    "GenerationLlmSnapshot",
    "GenerationReview",
    "GenerationTemplateSnapshot",
    "LlmCache",
    "LlmProvider",
    "PushEvent",
    "PushEventTarget",
    "ReadmeGeneration",
    "ReadmeSettings",
    "ReadmeTemplate",
]
