"""Creation of queued generations (versioning and superseding of stale drafts)."""

import uuid

from app.application.ports import UnitOfWork
from app.application.services.generation.order import GenerationOrder
from app.domain.errors import GenerationError
from app.domain.models import ReadmeGeneration


class GenerationFactory:
    async def create(
        self, uow: UnitOfWork, settings_id: uuid.UUID, order: GenerationOrder
    ) -> ReadmeGeneration:
        settings = await uow.settings.get(settings_id, for_update=True)
        if settings is None:
            raise GenerationError("settings_not_found")
        if not settings.has_repository_target:
            raise GenerationError("repository_not_configured")

        branch = order.branch or settings.branch
        if not branch:
            raise GenerationError("branch_not_configured")

        provider_id = order.provider_id or settings.provider_id
        model = order.model
        if model is None and provider_id == settings.provider_id:
            model = settings.model
        if model is not None:
            provider = (
                await uow.providers.get_active(provider_id)
                if provider_id
                else await uow.providers.find_default()
            )
            if provider is None or model not in provider.available_models:
                raise GenerationError(
                    "model_not_configured", "Model is not saved for the selected provider"
                )

            provider_id = provider.id

        generation = ReadmeGeneration.queue(
            service_id=settings.service_id,
            branch=branch,
            version=await uow.generations.next_version(settings.service_id, branch),
            trigger=order.trigger,
            trigger_ref=order.trigger_ref,
            source_sha=order.source_sha,
            created_by=order.created_by,
            commit_requested=order.commit_requested and not settings.review_required,
            template_id=order.template_id or settings.template_id,
            provider_id=provider_id,
            requested_model=model,
        )
        uow.generations.add(generation)
        await uow.flush()
        # A new generation makes any uncommitted output of the same service/branch stale.
        # Old content stays for history, but an accidental commit of outdated text
        # (including approved generations whose previous commit failed) is blocked.
        await uow.generations.supersede_older(generation)
        return generation
