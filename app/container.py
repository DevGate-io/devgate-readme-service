"""Composition root: builds the service graph once per process.

Every dependency is wired here and nowhere else. Presentation and worker code
asks the container (via `get_container()`) instead of constructing services.
"""

from functools import lru_cache

from app.application.services.commit_service import CommitService
from app.application.services.context_service import ContextService
from app.application.services.generation_service import GenerationService
from app.application.services.provider_service import ProviderService
from app.application.services.push_service import PushService
from app.application.services.review_service import ReviewService
from app.application.services.settings_service import SettingsService
from app.application.services.template_service import TemplateService
from app.infrastructure.clients import CatalogClient, IntegrationClient, UserClient


class Container:
    def __init__(self) -> None:
        # Infrastructure clients: stateless wrappers, safe to share.
        self.catalog_client = CatalogClient()
        self.integration_client = IntegrationClient()
        self.user_client = UserClient()

        self.context_service = ContextService(
            catalog=self.catalog_client,
            integration=self.integration_client,
            users=self.user_client,
        )
        self.commit_service = CommitService(client=self.integration_client)
        self.generation_service = GenerationService(
            commit=self.commit_service,
            context=self.context_service,
        )
        self.push_service = PushService(generations=self.generation_service)
        self.review_service = ReviewService(generations=self.generation_service)
        self.settings_service = SettingsService()
        self.template_service = TemplateService()
        self.provider_service = ProviderService()


@lru_cache(maxsize=1)
def get_container() -> Container:
    return Container()
