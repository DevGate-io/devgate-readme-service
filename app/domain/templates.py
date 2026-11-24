"""README template rendering policy (sandboxed Jinja2)."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from jinja2 import StrictUndefined, TemplateSyntaxError, meta
from jinja2.exceptions import SecurityError
from jinja2.sandbox import SandboxedEnvironment

from app.domain.errors import TemplateValidationError

DEFAULT_REQUIRED_SECTIONS = ["О проекте", "Возможности", "Быстрый старт", "Конфигурация"]

DEFAULT_TEMPLATE = """# {{ facts.name }}

{{ facts.description or "Описание проекта пока не заполнено." }}

## О проекте

{{ fill("2–4 предложения: какую задачу решает сервис и для кого.") }}

## Возможности

{{ fill("5–8 ключевых возможностей сервиса, каждая с пояснением в одно предложение.") }}

## Стек

{% if facts.language %}- Язык: {{ facts.language }}
{% endif %}{% if facts.tags %}- Теги: {{ facts.tags | join(", ") }}
{% endif %}{% if facts.dependencies %}- Зависимости: {{ facts.dependencies | join(", ") }}
{% endif %}
{{ fill("Дополнительные технологии и библиотеки, которые видны из манифестов.") }}

## Быстрый старт

```bash
{{ facts.install_command or "# Установка зависимостей" }}
{{ facts.run_command or "# Запуск сервиса" }}
```

{{ fill("Пошаговая инструкция запуска, если её можно вывести из файлов проекта.") }}

## Конфигурация

{% if facts.env_keys %}| Переменная | Назначение |
|---|---|
{% for key in facts.env_keys %}| `{{ key }}` | {{ fill("назначение переменной " ~ key) }} |
{% endfor %}{% else %}Сервис не требует обязательных переменных окружения, либо они
не найдены в репозитории.
{% endif %}

## Структура проекта

{{ facts.tree_summary }}

## Разработка

{{ fill("Как запускать тесты, линтеры и сборку; что важно знать контрибьютору.") }}

## Документация

{% if facts.docs_url %}- Документация: {{ facts.docs_url }}
{% endif %}{% if facts.repo_url %}- Репозиторий: {{ facts.repo_url }}
{% endif %}{% if facts.project_name %}- Проект: {{ facts.project_name }}
{% endif %}{% if facts.team_name %}- Команда: {{ facts.team_name }}
{% endif %}
{{ fill("Ссылки на дополнительные материалы, если они есть.") }}
"""


@dataclass(frozen=True, slots=True)
class RenderedTemplate:
    content: str
    instructions: list[str]


@dataclass(slots=True)
class _FillMarkers:
    """Callable bound to ``fill()``: records an instruction and emits its marker."""

    instructions: list[str] = field(default_factory=list)

    def __call__(self, instruction: str) -> str:
        self.instructions.append(instruction)
        return f"<!--AI:{len(self.instructions)}-->"


class ReadmeTemplateEngine:
    """Sandboxed Jinja2 engine for README skeletons.

    ``fill("instruction")`` leaves an ``<!--AI:n-->`` marker for the LLM and
    ``render_env()``/``env_table`` render a table of env names without values.
    ``include``/``extends``/``import`` are forbidden.
    """

    MAX_LENGTH = 50_000
    _FORBIDDEN_TAGS = re.compile(r"\{%\s*(include|extends|import|from)\b")

    def builtin(self) -> str:
        return DEFAULT_TEMPLATE

    def validate(self, content: str) -> None:
        if not content.strip():
            raise TemplateValidationError("template content is empty")
        if len(content) > self.MAX_LENGTH:
            raise TemplateValidationError(f"template is longer than {self.MAX_LENGTH} characters")
        if self._FORBIDDEN_TAGS.search(content):
            raise TemplateValidationError("template includes/extends/imports are not allowed")

        try:
            meta.find_undeclared_variables(self._environment().parse(content))
        except TemplateSyntaxError as exc:
            raise TemplateValidationError(f"invalid Jinja2 template: {exc.message}") from exc
        except SecurityError as exc:
            raise TemplateValidationError(f"unsafe Jinja2 template: {exc}") from exc

    def render(self, content: str, facts: Mapping[str, Any]) -> RenderedTemplate:
        self.validate(content)
        markers = _FillMarkers()

        env = self._environment()
        env.globals["fill"] = markers
        env.globals["render_env"] = self.env_table
        env.filters["env_table"] = self.env_table
        try:
            rendered = env.from_string(content).render(facts=facts)
        except TemplateSyntaxError as exc:
            raise TemplateValidationError(f"invalid Jinja2 template: {exc.message}") from exc
        except Exception as exc:
            raise TemplateValidationError(f"template render failed: {exc}") from exc

        return RenderedTemplate(content=rendered.strip() + "\n", instructions=markers.instructions)

    @staticmethod
    def env_table(env_keys: Iterable[str]) -> str:
        keys = list(env_keys)
        if not keys:
            return "_Переменные окружения не найдены._"
        lines = ["| Переменная | Назначение |", "|---|---|"]
        lines.extend(f"| `{key}` | _уточняется_ |" for key in keys)
        return "\n".join(lines)

    @staticmethod
    def _environment() -> SandboxedEnvironment:
        env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
        env.filters["code"] = lambda value: f"`{value}`"
        return env
