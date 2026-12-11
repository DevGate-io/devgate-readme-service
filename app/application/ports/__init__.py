"""Ports: abstractions the application layer depends on (implemented in infrastructure)."""

from app.application.ports.audit import AuditEvent, AuditPublisher
from app.application.ports.gateways import (
    CatalogGateway,
    RepositoryFileReader,
    RepositoryGateway,
    RepositoryReader,
    RepositoryWriter,
    TeamDirectory,
)
from app.application.ports.journal import GenerationJournal
from app.application.ports.llm import LlmClient
from app.application.ports.locks import DistributedLock, LockManager
from app.application.ports.persistence import (
    GenerationEventRepository,
    GenerationRepository,
    LlmCacheRepository,
    MetricsRepository,
    ProviderRepository,
    PushEventRepository,
    SettingsRepository,
    TemplateRepository,
    UnitOfWork,
    UnitOfWorkFactory,
)
from app.application.ports.security import SecretCipher, ServiceCredentials
from app.application.ports.tasks import TaskQueue

__all__ = [
    "AuditEvent",
    "AuditPublisher",
    "CatalogGateway",
    "DistributedLock",
    "GenerationEventRepository",
    "GenerationJournal",
    "GenerationRepository",
    "LlmCacheRepository",
    "LlmClient",
    "LockManager",
    "MetricsRepository",
    "ProviderRepository",
    "PushEventRepository",
    "RepositoryFileReader",
    "RepositoryGateway",
    "RepositoryReader",
    "RepositoryWriter",
    "SecretCipher",
    "ServiceCredentials",
    "SettingsRepository",
    "TaskQueue",
    "TeamDirectory",
    "TemplateRepository",
    "UnitOfWork",
    "UnitOfWorkFactory",
]
