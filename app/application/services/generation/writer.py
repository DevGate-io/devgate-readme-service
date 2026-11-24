"""LLM writing step: cache lookup, completion, validation and one repair attempt."""

from dataclasses import dataclass

from app.application.ports import LlmClient, UnitOfWork
from app.application.services.generation.aborts import StepFailed
from app.application.services.generation.prompts import PreparedPrompt, ReadmePromptBuilder
from app.application.services.generation.resolvers import ResolvedProvider, ResolvedTemplate
from app.domain.content import MarkdownValidator
from app.domain.errors import LlmError, ValidationError


@dataclass(frozen=True, slots=True)
class LlmDraft:
    content: str
    cached: bool


class LlmReadmeWriter:
    def __init__(
        self, llm: LlmClient, validator: MarkdownValidator, prompts: ReadmePromptBuilder
    ) -> None:
        self._llm = llm
        self._validator = validator
        self._prompts = prompts

    async def write(
        self,
        uow: UnitOfWork,
        prompt: PreparedPrompt,
        provider: ResolvedProvider,
        template: ResolvedTemplate,
    ) -> LlmDraft:
        cached = await self._valid_cached(uow, prompt, template)
        if cached is not None:
            return LlmDraft(content=cached, cached=True)

        try:
            raw = await self._llm.chat(provider.config, prompt.system, prompt.user)
        except LlmError as exc:
            raise StepFailed("llm_failed", str(exc)) from exc

        content = await self._validated_or_repaired(raw, prompt, provider, template)
        await uow.llm_cache.put(prompt.hash, provider.config, content)
        return LlmDraft(content=content, cached=False)

    async def _valid_cached(
        self, uow: UnitOfWork, prompt: PreparedPrompt, template: ResolvedTemplate
    ) -> str | None:
        cached = await uow.llm_cache.get(prompt.hash)
        if cached is None:
            return None
        try:
            return self._validator.validate_generated(cached, template.required_sections)
        except ValidationError:
            return None

    async def _validated_or_repaired(
        self,
        raw: str,
        prompt: PreparedPrompt,
        provider: ResolvedProvider,
        template: ResolvedTemplate,
    ) -> str:
        try:
            return self._validator.validate_generated(raw, template.required_sections)
        except ValidationError as first_error:
            repair_prompt = self._prompts.repair(
                raw, str(first_error), template.required_sections, template.language
            )
        try:
            repaired = await self._llm.chat(provider.config, prompt.system, repair_prompt)
            return self._validator.validate_generated(repaired, template.required_sections)
        except (LlmError, ValidationError) as exc:
            raise StepFailed("validation_failed", str(exc)) from exc
