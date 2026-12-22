"""Ports: abstractions the application layer depends on (implemented in infrastructure)."""

from app.core.ports.audit import AuditEvent, AuditPublisher
from app.core.ports.gateways import (
    CatalogGateway,
    RepositoryFileReader,
    RepositoryGateway,
    RepositoryReader,
    RepositoryWriter,
    TeamDirectory,
)
from app.core.ports.journal import GenerationJournal
from app.core.ports.llm import LlmClient
from app.core.ports.locks import DistributedLock, LockManager
from app.core.ports.persistence import (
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
from app.core.ports.security import SecretCipher, ServiceCredentials
from app.core.ports.tasks import TaskQueue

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
