"""SQLAlchemy repositories, one per aggregate."""

from app.infrastructure.persistence.repositories.defaultable import (
    SqlAlchemyProviderRepository,
    SqlAlchemyTemplateRepository,
)
from app.infrastructure.persistence.repositories.generation_events import (
    SqlAlchemyGenerationEventRepository,
)
from app.infrastructure.persistence.repositories.generations import (
    SqlAlchemyGenerationRepository,
)
from app.infrastructure.persistence.repositories.llm_cache import SqlAlchemyLlmCacheRepository
from app.infrastructure.persistence.repositories.metrics import SqlAlchemyMetricsRepository
from app.infrastructure.persistence.repositories.push_events import (
    SqlAlchemyPushEventRepository,
)
from app.infrastructure.persistence.repositories.settings import SqlAlchemySettingsRepository

__all__ = [
    "SqlAlchemyGenerationEventRepository",
    "SqlAlchemyGenerationRepository",
    "SqlAlchemyLlmCacheRepository",
    "SqlAlchemyMetricsRepository",
    "SqlAlchemyProviderRepository",
    "SqlAlchemyPushEventRepository",
    "SqlAlchemySettingsRepository",
    "SqlAlchemyTemplateRepository",
]
