"""README template use cases."""

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.dto.templates import (
    TemplateCreate,
    TemplateResponse,
    TemplateUpdate,
)
from app.application.mappers import template_response
from app.domain.errors import BadRequestError, DuplicateEntityError, NotFoundError
from app.domain.models import ReadmeTemplate
from app.domain.templates import validate_template
from app.infrastructure.messaging.audit import publish_audit


class TemplateService:
    async def list_templates(
        self, session: AsyncSession, *, include_inactive: bool = False
    ) -> list[TemplateResponse]:
        stmt = select(ReadmeTemplate)
        if not include_inactive:
            stmt = stmt.where(ReadmeTemplate.is_active.is_(True))
        rows = (
            await session.scalars(
                stmt.order_by(ReadmeTemplate.is_default.desc(), ReadmeTemplate.name)
            )
        ).all()
        return [template_response(row) for row in rows]

    async def get_template(
        self, session: AsyncSession, template_id: uuid.UUID, *, include_inactive: bool = False
    ) -> TemplateResponse:
        row = await self._get_row(session, template_id, include_inactive=include_inactive)
        return template_response(row)

    async def create_template(
        self, session: AsyncSession, body: TemplateCreate, *, actor: str
    ) -> TemplateResponse:
        self.validate_content(body.content)
        exists = await session.scalar(
            select(ReadmeTemplate.id).where(ReadmeTemplate.name == body.name)
        )
        if exists is not None:
            raise DuplicateEntityError("template name already exists")

        if body.is_default:
            await session.execute(update(ReadmeTemplate).values(is_default=False))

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
        session.add(row)
        await session.commit()
        await session.refresh(row)
        await publish_audit(
            "readme.template.created",
            actor,
            "readme-template",
            row.id,
            row.name,
            {"name": row.name, "isDefault": row.is_default},
        )
        return template_response(row)

    async def update_template(
        self, session: AsyncSession, template_id: uuid.UUID, body: TemplateUpdate, *, actor: str
    ) -> TemplateResponse:
        row = await self._get_row(session, template_id, include_inactive=True)
        values = body.model_dump(exclude_unset=True)

        if "content" in values:
            self.validate_content(values["content"])

        if "name" in values and values["name"] != row.name:
            exists = await session.scalar(
                select(ReadmeTemplate.id).where(
                    ReadmeTemplate.name == values["name"], ReadmeTemplate.id != row.id
                )
            )
            if exists is not None:
                raise DuplicateEntityError("template name already exists")

        if values.get("is_default") is True and not row.is_default:
            await session.execute(update(ReadmeTemplate).values(is_default=False))

        for key, value in values.items():
            setattr(row, key, value)
        row.updated_by = actor
        await session.commit()
        await session.refresh(row)
        await publish_audit(
            "readme.template.updated",
            actor,
            "readme-template",
            row.id,
            row.name,
            {"name": row.name, "isDefault": row.is_default, "isActive": row.is_active},
        )
        return template_response(row)

    async def delete_template(
        self, session: AsyncSession, template_id: uuid.UUID, *, actor: str
    ) -> None:
        row = await self._get_row(session, template_id, include_inactive=True)
        row.is_active = False
        row.is_default = False
        row.updated_by = actor
        await session.commit()
        await publish_audit(
            "readme.template.deleted",
            actor,
            "readme-template",
            row.id,
            row.name,
            {"name": row.name},
        )

    def validate_content(self, content: str) -> None:
        try:
            validate_template(content)
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc

    async def _get_row(
        self, session: AsyncSession, template_id: uuid.UUID, *, include_inactive: bool
    ) -> ReadmeTemplate:
        row = await session.get(ReadmeTemplate, template_id)
        if row is None or (not include_inactive and not row.is_active):
            raise NotFoundError("template not found")
        return row
