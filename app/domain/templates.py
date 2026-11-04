"""README template rendering policy (sandboxed Jinja2)."""

import re
from dataclasses import dataclass
from typing import Any

from jinja2 import StrictUndefined, TemplateSyntaxError, meta
from jinja2.exceptions import SecurityError
from jinja2.sandbox import SandboxedEnvironment

MAX_TEMPLATE_LENGTH = 50_000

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


def _environment() -> SandboxedEnvironment:
    env = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)
    env.filters["code"] = lambda value: f"`{value}`"
    return env


def builtin_template() -> str:
    return DEFAULT_TEMPLATE


def render_env(env_keys: list[str]) -> str:
    if not env_keys:
        return "_Переменные окружения не найдены._"
    lines = ["| Переменная | Назначение |", "|---|---|"]
    for key in env_keys:
        lines.append(f"| `{key}` | _уточняется_ |")
    return "\n".join(lines)


def validate_template(content: str) -> None:
    if not content.strip():
        raise ValueError("template content is empty")
    if len(content) > MAX_TEMPLATE_LENGTH:
        raise ValueError(f"template is longer than {MAX_TEMPLATE_LENGTH} characters")
    if re.search(r"\{%\s*(include|extends|import|from)\b", content):
        raise ValueError("template includes/extends/imports are not allowed")

    env = _environment()
    try:
        parsed = env.parse(content)
        meta.find_undeclared_variables(parsed)
    except TemplateSyntaxError as exc:
        raise ValueError(f"invalid Jinja2 template: {exc.message}") from exc
    except SecurityError as exc:
        raise ValueError(f"unsafe Jinja2 template: {exc}") from exc


def render_template(content: str, facts: dict[str, Any]) -> RenderedTemplate:
    validate_template(content)
    instructions: list[str] = []
    counter = 0

    def fill(instruction: str) -> str:
        nonlocal counter
        counter += 1
        instructions.append(instruction)
        return f"<!--AI:{counter}-->"

    env = _environment()
    env.globals["fill"] = fill
    env.globals["render_env"] = lambda keys: render_env(list(keys))
    env.filters["env_table"] = lambda keys: render_env(list(keys))
    try:
        rendered = env.from_string(content).render(facts=facts)
    except TemplateSyntaxError as exc:
        raise ValueError(f"invalid Jinja2 template: {exc.message}") from exc
    except Exception as exc:
        raise ValueError(f"template render failed: {exc}") from exc

    return RenderedTemplate(content=rendered.strip() + "\n", instructions=instructions)
