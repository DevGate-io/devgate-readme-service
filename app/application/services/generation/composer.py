"""Draft composition: template skeleton → prompt → validated LLM Markdown."""

from dataclasses import dataclass
from typing import Any

from app.application.ports import UnitOfWork
from app.application.services.context import CollectedContext
from app.application.services.generation.aborts import StepFailed
from app.application.services.generation.prompts import ReadmePromptBuilder
from app.application.services.generation.resolvers import ResolvedProvider, ResolvedTemplate
from app.application.services.generation.writer import LlmReadmeWriter
from app.domain.content import normalize_markdown
from app.domain.errors import TemplateValidationError
from app.domain.models import ReadmeGeneration, ReadmeSettings
from app.domain.templates import ReadmeTemplateEngine, RenderedTemplate


@dataclass(frozen=True, slots=True)
class ReadmeDraft:
    content: str
    sources: dict[str, Any]


class ReadmeComposer:
    def __init__(
        self,
        engine: ReadmeTemplateEngine,
        prompts: ReadmePromptBuilder,
        writer: LlmReadmeWriter,
    ) -> None:
        self._engine = engine
        self._prompts = prompts
        self._writer = writer

    async def compose(
        self,
        uow: UnitOfWork,
        *,
        generation: ReadmeGeneration,
        settings: ReadmeSettings,
        template: ResolvedTemplate,
        provider: ResolvedProvider,
        context: CollectedContext,
    ) -> ReadmeDraft:
        skeleton, notes = self._render_skeleton(template, context)
        prompt = self._prompts.build(
            context.to_prompt_payload(
                service_id=generation.service_id,
                repo_full_name=settings.repo_full_name or "",
                branch=generation.branch,
                output_path=settings.output_path,
                language=template.language,
            ),
            skeleton,
            provider.config,
        )
        # Recorded before the LLM call so that a failed run still shows its prompt hash.
        generation.record_prompt_hash(prompt.hash)
        written = await self._writer.write(uow, prompt, provider, template)

        sources = dict(context.sources)
        if notes:
            sources["notes"] = [*sources.get("notes", []), *notes]
        sources["llm"] = {
            "provider": provider.provider_name,
            "kind": provider.config.kind,
            "model": provider.config.model,
            "cached": written.cached,
            "promptHash": prompt.hash,
        }
        return ReadmeDraft(
            content=normalize_markdown(written.content),
            sources={**sources, "context": context.sources},
        )

    def _render_skeleton(
        self, template: ResolvedTemplate, context: CollectedContext
    ) -> tuple[RenderedTemplate, list[str]]:
        try:
            return self._engine.render(template.content, context.facts), []
        except TemplateValidationError as exc:
            if template.is_user_selected:
                raise StepFailed("template_render_failed", str(exc)) from exc
            fallback = self._engine.render(self._engine.builtin(), context.facts)
            return fallback, [f"Шаблон не отрендерился, использован встроенный: {exc}"]
