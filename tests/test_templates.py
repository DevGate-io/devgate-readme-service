import pytest

from app.domain.content import MarkdownValidator, normalize_markdown
from app.domain.errors import ValidationError
from app.domain.templates import DEFAULT_REQUIRED_SECTIONS, ReadmeTemplateEngine

engine = ReadmeTemplateEngine()
validator = MarkdownValidator()


def _facts() -> dict:
    return {
        "name": "Payments API",
        "description": "Internal payments service",
        "language": "Python",
        "tags": ["payments"],
        "dependencies": ["fastapi", "sqlalchemy"],
        "env_keys": ["DATABASE_URL"],
        "tree_summary": "Всего записей: 2.",
        "install_command": "pip install -e .",
        "run_command": "make run",
        "docs_url": "",
        "repo_url": "https://github.com/acme/payments-api",
        "project_name": "Payments",
        "team_name": "Core",
    }


def test_builtin_template_renders_markers_and_facts() -> None:
    rendered = engine.render(engine.builtin(), _facts())
    assert "# Payments API" in rendered.content
    assert "<!--AI:" in rendered.content
    assert "DATABASE_URL" in rendered.content
    assert len(rendered.instructions) >= 5


def test_custom_template_can_render_without_markers() -> None:
    template = "# {{ facts.name }}\n\n## О проекте\n\nОписание.\n"
    engine.validate(template)
    rendered = engine.render(template, _facts())
    assert rendered.content.startswith("# Payments API")
    assert rendered.instructions == []


def test_template_rejects_include() -> None:
    with pytest.raises(ValueError):
        engine.validate('{% include "secret.md" %}')


def test_validator_rejects_unresolved_markers() -> None:
    with pytest.raises(ValidationError):
        validator.validate_generated("# Test\n\n<!--AI:1-->\n" + "x" * 300, [])


def test_validator_requires_sections() -> None:
    content = "# Test\n\n" + "x" * 300
    with pytest.raises(ValidationError):
        validator.validate_generated(content, DEFAULT_REQUIRED_SECTIONS)


def test_validator_accepts_valid_readme() -> None:
    content = (
        "# Test\n\n"
        + "Описание. " * 40
        + "\n\n## О проекте\n\nText\n\n## Возможности\n\nText\n\n"
        + "## Быстрый старт\n\nText\n\n## Конфигурация\n\nText\n"
    )
    result = validator.validate_generated(content, DEFAULT_REQUIRED_SECTIONS)
    assert result.endswith("\n")
    assert normalize_markdown(result) == result
