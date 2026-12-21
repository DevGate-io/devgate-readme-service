"""Composition root: builds the object graph once per process.

``Adapters`` holds every infrastructure implementation of an application port;
``Container`` wires use cases on top of them. This is the only module that
knows concrete classes — tests replace adapters via ``dataclasses.replace``.
"""

from dataclasses import dataclass
from functools import lru_cache

from app.application.ports import (
    AuditPublisher,
    CatalogGateway,
    GenerationJournal,
    LlmClient,
    RepositoryGateway,
    SecretCipher,
    ServiceCredentials,
    TaskQueue,
    TeamDirectory,
)
from app.application.services.audit_trail import AuditTrail
from app.application.services.commit import CommitAuthor, CommitGate, CommitService
from app.application.services.context import (
    CatalogContextLoader,
    CommandAnalyzer,
    ContextFileFetcher,
    ContextFileSelector,
    ContextLimits,
    ContextService,
    DependencyAnalyzer,
    RepositoryAnalyzer,
    RepositoryContextLoader,
)
from app.application.services.generation import (
    DraftFinalizer,
    EnvLlmDefaults,
    FollowUpScheduler,
    GenerationDispatcher,
    GenerationFactory,
    GenerationOutcomes,
    GenerationPipeline,
    GenerationQueryService,
    GenerationRunner,
    LlmReadmeWriter,
    ManualGenerationService,
    ProviderResolver,
    ReadmeComposer,
    ReadmePromptBuilder,
    SqlGenerationJournal,
    TemplateResolver,
)
from app.application.services.metrics import MetricsService
from app.application.services.provider_service import ProviderService
from app.application.services.push import (
    BotIdentity,
    PushEventQueryService,
    PushService,
    PushTargetPlanner,
    PushTriggerPolicy,
    RelevantChangesFilter,
)
from app.application.services.review_service import ReviewService
from app.application.services.settings_service import SettingsService
from app.application.services.template_service import TemplateService
from app.config import Settings, get_settings
from app.domain.content import MarkdownLimits, MarkdownValidator
from app.domain.templates import ReadmeTemplateEngine
from app.infrastructure.clients import CatalogClient, IntegrationClient, UserClient
from app.infrastructure.llm import (
    AnthropicAdapter,
    LlmGateway,
    LlmHttpOptions,
    OllamaAdapter,
    OpenAiCompatibleAdapter,
)
from app.infrastructure.messaging import (
    BrokerProbe,
    CeleryTaskQueue,
    RabbitAuditPublisher,
    ScmPushConsumer,
    ScmQueueBinding,
)
from app.infrastructure.persistence import (
    AdvisoryLockManager,
    Database,
    SqlAlchemyUnitOfWorkFactory,
)
from app.infrastructure.security import (
    AccessTokenDecoder,
    AesGcmSecretCipher,
    JwtSecret,
    ServiceTokenIssuer,
)


@dataclass(frozen=True, slots=True)
class Adapters:
    database: Database
    audit: AuditPublisher
    llm: LlmClient
    task_queue: TaskQueue
    catalog: CatalogGateway
    repository: RepositoryGateway
    teams: TeamDirectory
    credentials: ServiceCredentials
    cipher: SecretCipher

    @classmethod
    def from_settings(cls, cfg: Settings) -> "Adapters":
        llm_options = LlmHttpOptions(
            timeout_s=cfg.llm_timeout_s,
            temperature=cfg.llm_temperature,
            max_output_tokens=cfg.llm_max_output_tokens,
        )
        jwt_secret = JwtSecret(cfg.jwt_secret_base64, environment=cfg.environment)
        return cls(
            database=Database.from_dsn(cfg.postgres_dsn),
            audit=RabbitAuditPublisher(cfg.amqp_url),
            llm=LlmGateway(
                [
                    OllamaAdapter(llm_options),
                    OpenAiCompatibleAdapter(llm_options),
                    AnthropicAdapter(llm_options),
                ]
            ),
            task_queue=CeleryTaskQueue(),
            catalog=CatalogClient(cfg.catalog_service_url, timeout_s=cfg.upstream_timeout_s),
            repository=IntegrationClient(
                cfg.integration_service_url, timeout_s=cfg.upstream_timeout_s
            ),
            teams=UserClient(cfg.user_service_url, timeout_s=cfg.upstream_timeout_s),
            credentials=ServiceTokenIssuer(jwt_secret, ttl_seconds=cfg.readme_service_token_ttl_s),
            cipher=AesGcmSecretCipher(cfg.readme_credentials_key),
        )


class Container:
    def __init__(
        self,
        settings: Settings | None = None,
        adapters: Adapters | None = None,
        journal: GenerationJournal | None = None,
    ) -> None:
        cfg = settings or get_settings()
        infra = adapters or Adapters.from_settings(cfg)
        self.settings = cfg
        self.adapters = infra

        # ---- infrastructure derived from the adapters --------------------------------
        self.database = infra.database
        self.uow_factory = SqlAlchemyUnitOfWorkFactory(infra.database.session_factory)
        self.journal = journal or SqlGenerationJournal(self.uow_factory)
        self.broker_probe = BrokerProbe(cfg.amqp_url)
        self.token_decoder = AccessTokenDecoder(
            JwtSecret(cfg.jwt_secret_base64, environment=cfg.environment)
        )
        locks = AdvisoryLockManager(infra.database.engine)

        # ---- domain services ---------------------------------------------------------
        template_engine = ReadmeTemplateEngine()
        validator = MarkdownValidator(MarkdownLimits(cfg.readme_min_length, cfg.readme_max_length))
        audit = AuditTrail(infra.audit)

        # ---- context collection ------------------------------------------------------
        limits = ContextLimits(
            max_files=cfg.readme_context_max_files,
            max_bytes=cfg.readme_context_max_bytes,
            token_budget=cfg.readme_token_budget,
        )
        self.context_service = ContextService(
            catalog=CatalogContextLoader(infra.catalog, infra.teams),
            repository=RepositoryContextLoader(
                infra.repository,
                ContextFileSelector(limits.max_files),
                ContextFileFetcher(infra.repository, limits.max_bytes),
            ),
            analyzer=RepositoryAnalyzer(DependencyAnalyzer(), CommandAnalyzer()),
            limits=limits,
        )

        # ---- generation lifecycle ----------------------------------------------------
        self.generation_factory = GenerationFactory()
        self.dispatcher = GenerationDispatcher(
            infra.task_queue, self.uow_factory, self.journal, audit
        )
        outcomes = GenerationOutcomes(audit, self.journal)
        self.commit_service = CommitService(
            infra.repository,
            audit,
            CommitAuthor(cfg.readme_commit_author_name, cfg.readme_commit_author_email),
            self.journal,
        )
        self.commit_gate = CommitGate(self.commit_service, outcomes, infra.credentials)

        prompts = ReadmePromptBuilder()
        followups = FollowUpScheduler(self.generation_factory, self.dispatcher)
        pipeline = GenerationPipeline(
            credentials=infra.credentials,
            templates=TemplateResolver(template_engine),
            providers=ProviderResolver(infra.cipher, self._env_llm_defaults(cfg)),
            context=self.context_service,
            composer=ReadmeComposer(
                template_engine, prompts, LlmReadmeWriter(infra.llm, validator, prompts)
            ),
            finalizer=DraftFinalizer(self.commit_service, outcomes, audit, self.journal),
            outcomes=outcomes,
            followups=followups,
            journal=self.journal,
        )
        self.generation_runner = GenerationRunner(
            self.uow_factory, locks, pipeline, outcomes, audit, self.journal
        )
        self.manual_generations = ManualGenerationService(
            self.generation_factory, self.dispatcher, followups, self.journal, audit
        )
        self.generation_queries = GenerationQueryService()
        self.metrics_service = MetricsService()

        # ---- push intake -------------------------------------------------------------
        self.push_service = PushService(
            self.uow_factory,
            PushTargetPlanner(
                PushTriggerPolicy(
                    BotIdentity(cfg.readme_commit_author_name, cfg.readme_commit_author_email),
                    RelevantChangesFilter(),
                ),
                self.generation_factory,
            ),
            self.dispatcher,
        )
        self.push_event_queries = PushEventQueryService()
        self.scm_consumer = ScmPushConsumer(
            self.push_service,
            ScmQueueBinding(
                amqp_url=cfg.amqp_url,
                exchange=cfg.scm_exchange,
                routing_key=cfg.scm_routing_key,
                queue=cfg.scm_queue,
            ),
        )

        # ---- review and configuration ------------------------------------------------
        self.review_service = ReviewService(self.commit_gate, validator, audit, self.journal)
        self.settings_service = SettingsService(audit)
        self.template_service = TemplateService(template_engine, audit)
        self.provider_service = ProviderService(infra.cipher, infra.llm)

    @staticmethod
    def _env_llm_defaults(cfg: Settings) -> EnvLlmDefaults:
        return EnvLlmDefaults(
            kind=cfg.llm_default_provider,
            ollama_base_url=cfg.llm_ollama_base_url,
            ollama_model=cfg.llm_ollama_model,
            api_base_url=cfg.llm_api_base_url,
            api_model=cfg.llm_api_model,
            api_key=cfg.llm_api_key or None,
        )


@lru_cache(maxsize=1)
def get_container() -> Container:
    return Container()
