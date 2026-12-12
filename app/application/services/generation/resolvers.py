"""Which template and LLM provider a generation uses.

Precedence: explicit request → service settings → active default → built-in/env.
"""

import uuid
from dataclasses import dataclass

from app.application.ports import SecretCipher, UnitOfWork
from app.domain.constants import BUILTIN_TEMPLATE_NAME, DEFAULT_LANGUAGE
from app.domain.content import content_sha256
from app.domain.errors import CryptoNotConfigured, GenerationError
from app.domain.models import LlmProvider, ReadmeSettings, ReadmeTemplate
from app.domain.templates import DEFAULT_REQUIRED_SECTIONS, ReadmeTemplateEngine
from app.domain.value_objects import LlmConfig


@dataclass(frozen=True, slots=True)
class ResolvedTemplate:
    content: str
    name: str
    required_sections: list[str]
    language: str
    template_id: uuid.UUID | None
    source: str

    @property
    def content_sha256(self) -> str:
        return content_sha256(self.content)

    @property
    def is_user_selected(self) -> bool:
        """Explicit/settings templates must render; others fall back to the built-in one."""
        return self.source in ("explicit", "settings")

    @classmethod
    def from_row(cls, row: ReadmeTemplate, source: str) -> "ResolvedTemplate":
        return cls(
            content=row.content,
            name=row.name,
            required_sections=list(row.required_sections or []),
            language=row.language or DEFAULT_LANGUAGE,
            template_id=row.id,
            source=source,
        )


@dataclass(frozen=True, slots=True)
class ResolvedProvider:
    config: LlmConfig
    provider_id: uuid.UUID | None
    provider_name: str
    source: str


@dataclass(frozen=True, slots=True)
class EnvLlmDefaults:
    """Provider used when no provider row is configured (``LLM_*`` environment)."""

    kind: str
    ollama_base_url: str
    ollama_model: str
    api_base_url: str
    api_model: str
    api_key: str | None

    def config(self) -> LlmConfig:
        if self.kind == "ollama":
            return LlmConfig(kind="ollama", base_url=self.ollama_base_url, model=self.ollama_model)
        if self.kind == "openai":
            return LlmConfig(
                kind="openai",
                base_url=self.api_base_url,
                model=self.api_model,
                api_key=self.api_key,
            )
        raise GenerationError(
            "provider_not_configured", f"unsupported default provider {self.kind}"
        )


class TemplateResolver:
    def __init__(self, engine: ReadmeTemplateEngine) -> None:
        self._engine = engine

    async def resolve(
        self, uow: UnitOfWork, settings: ReadmeSettings, requested_id: uuid.UUID | None = None
    ) -> ResolvedTemplate:
        if requested_id is not None:
            row = await uow.templates.get_active(requested_id)
            if row is None:
                raise GenerationError("template_not_found", f"template {requested_id} not found")
            return ResolvedTemplate.from_row(row, "explicit")

        if settings.template_id is not None:
            row = await uow.templates.get_active(settings.template_id)
            if row is not None:
                return ResolvedTemplate.from_row(row, "settings")

        row = await uow.templates.find_default()
        if row is not None:
            return ResolvedTemplate.from_row(row, "default")

        return ResolvedTemplate(
            content=self._engine.builtin(),
            name=BUILTIN_TEMPLATE_NAME,
            required_sections=list(DEFAULT_REQUIRED_SECTIONS),
            language=DEFAULT_LANGUAGE,
            template_id=None,
            source="builtin",
        )


class ProviderResolver:
    def __init__(self, cipher: SecretCipher, defaults: EnvLlmDefaults) -> None:
        self._cipher = cipher
        self._defaults = defaults

    async def resolve(
        self,
        uow: UnitOfWork,
        settings: ReadmeSettings,
        requested_id: uuid.UUID | None = None,
        requested_model: str | None = None,
    ) -> ResolvedProvider:
        row, source = await self._find_row(uow, settings, requested_id)
        if requested_model is not None and (
            row is None or requested_model not in row.available_models
        ):
            raise GenerationError(
                "model_not_configured", "Model is not saved for the selected provider"
            )
        if row is not None:
            return ResolvedProvider(
                config=row.llm_config(self._api_key(row), requested_model),
                provider_id=row.id,
                provider_name=row.name,
                source=source,
            )
        return ResolvedProvider(
            config=self._defaults.config(), provider_id=None, provider_name="env", source="env"
        )

    @staticmethod
    async def _find_row(
        uow: UnitOfWork, settings: ReadmeSettings, requested_id: uuid.UUID | None
    ) -> tuple[LlmProvider | None, str]:
        if requested_id is not None:
            row = await uow.providers.get_active(requested_id)
            if row is None:
                raise GenerationError("provider_not_found", f"provider {requested_id} not found")
            return row, "explicit"
        if settings.provider_id is not None:
            row = await uow.providers.get_active(settings.provider_id)
            if row is not None:
                return row, "settings"
        row = await uow.providers.find_default()
        return row, "default" if row is not None else "env"

    def _api_key(self, row: LlmProvider) -> str | None:
        if not row.api_key_encrypted:
            return None
        try:
            return self._cipher.decrypt(row.api_key_encrypted)
        except CryptoNotConfigured as exc:
            raise GenerationError("provider_key_invalid", str(exc)) from exc
