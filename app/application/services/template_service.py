"""README template use cases."""

import uuid

from app.application.dto.templates import TemplateCreate, TemplateResponse, TemplateUpdate
from app.application.mappers import template_response
from app.application.ports import UnitOfWork
from app.application.services.audit_trail import AuditTrail
from app.domain.errors import BadRequestError, DuplicateEntityError, NotFoundError
from app.domain.models import ReadmeTemplate
from app.domain.templates import ReadmeTemplateEngine


class TemplateService:
    """At most one active default template; deletion is a soft deactivation."""

    def __init__(self, engine: ReadmeTemplateEngine, audit: AuditTrail) -> None:
        self._engine = engine
        self._audit = audit

    async def list_templates(
        self, uow: UnitOfWork, *, include_inactive: bool = False
    ) -> list[TemplateResponse]:
        rows = await uow.templates.list_all(include_inactive=include_inactive)
        return [template_response(row) for row in rows]

    async def get_template(
        self, uow: UnitOfWork, template_id: uuid.UUID, *, include_inactive: bool = False
    ) -> TemplateResponse:
        row = await self._get_row(uow, template_id, include_inactive=include_inactive)
        return template_response(row)

    async def create_template(
        self, uow: UnitOfWork, body: TemplateCreate, *, actor: str
    ) -> TemplateResponse:
        self.validate_content(body.content)
        if await uow.templates.name_taken(body.name):
            raise DuplicateEntityError("template name already exists")
        if body.is_default:
            await uow.templates.clear_default()

        row = ReadmeTemplate(
            name=body.name,
            description=body.description,
            content=body.content,
            required_sections=body.required_sections,
            language=body.language,
            is_default=body.is_default,
            is_active=True,
            created_by=actor,
            updated_by=actor,
        )
        uow.templates.add(row)
        await uow.commit()
        await uow.refresh(row)
        await self._audit.template_created(row, actor=actor)
        return template_response(row)

    async def update_template(
        self, uow: UnitOfWork, template_id: uuid.UUID, body: TemplateUpdate, *, actor: str
    ) -> TemplateResponse:
        row = await self._get_row(uow, template_id, include_inactive=True)
        values = body.model_dump(exclude_unset=True)

        if "content" in values:
            self.validate_content(values["content"])
        if (
            "name" in values
            and values["name"] != row.name
            and await uow.templates.name_taken(values["name"], exclude_id=row.id)
        ):
            raise DuplicateEntityError("template name already exists")
        if values.get("is_default") is True and not row.is_default:
            await uow.templates.clear_default()

        row.update(values, actor=actor)
        await uow.commit()
        await uow.refresh(row)
        await self._audit.template_updated(row, actor=actor)
        return template_response(row)

    async def delete_template(
        self, uow: UnitOfWork, template_id: uuid.UUID, *, actor: str
    ) -> None:
        row = await self._get_row(uow, template_id, include_inactive=True)
        row.deactivate(actor=actor)
        await uow.commit()
        await self._audit.template_deleted(row, actor=actor)

    def validate_content(self, content: str) -> None:
        try:
            self._engine.validate(content)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc

    @staticmethod
    async def _get_row(
        uow: UnitOfWork, template_id: uuid.UUID, *, include_inactive: bool
    ) -> ReadmeTemplate:
        row = await uow.templates.get(template_id)
        if row is None or (not include_inactive and not row.is_active):
            raise NotFoundError("template not found")
        return row
