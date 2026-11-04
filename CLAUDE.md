# CLAUDE.md — devgate-readme-service

Гайд для AI-агентов по Python-сервису документации DevGate (порт **8091**, PostgreSQL
**5443**, БД `devgate_readme`). Полная спека — `plans/devgate-readme-service-plan.md`,
публичное описание и API — `README.MD` рядом. Общие конвенции монорепо — корневой
`AGENTS.md`. README — MVP; architecture/API/runbook — Phase 2 в этом же сервисе.

## 1. Назначение и поток

Сервис получает push-события из `integration-service` через RabbitMQ, собирает контекст
каталога и репозитория, генерирует Markdown через Ollama/OpenAI-compatible API, отправляет
результат на человеческое ревью и только после одобрения коммитит README через
`POST /integrations/{id}/repository/commit`.

```text
scm.events/scm.push → app/listener.py → infrastructure/messaging/consumer.py
  → application/services/push_service.py → PushEvent/PushEventTarget
  → Celery readme.generate (app/workers/tasks.py)
  → application/services/generation_service.py: advisory lock → supersede → context → LLM → validate
  → review_status=pending (no commit)
  → presentation/api/routers/reviews.py: PATCH content / approve / reject
  → application/services/commit_service.py: optimistic commit (expectedContentSha) → audit
```

Настройки по умолчанию: `enabled=false`, ветка `main`, путь `README.md`, маркер
`[devgate-readme]`, `review_required=true`, `auto_commit=true` (legacy), `trigger_mode=every_push`,
cooldown 120 s. Ручная генерация создаёт pending-review; `force=true` только ADMIN.

## 2. Стек и окружение

Python 3.12 в Docker (`python:3.12-slim`; локально в этом окружении 3.14) · FastAPI ·
SQLAlchemy 2 async + asyncpg · Alembic · pydantic v2 + pydantic-settings · httpx · Jinja2
(sandboxed) · PyJWT · aio-pika · Celery · cryptography (AES-256-GCM).

Команды — только через `.venv`:

```bash
.venv/bin/pip install -e ".[dev]"
make dev        # uvicorn :8091 --reload
make worker     # celery worker, concurrency=1
make listener   # python -m app.listener
make migrate    # alembic upgrade head
make test       # pytest (SQLite)
make lint       # ruff check + format --check
make typecheck  # mypy --strict app
make fmt        # ruff --fix + format
make up         # docker compose: postgres/app/worker/listener
```

## 3. Структура (DDD-слои)

Зависимости направлены внутрь: `presentation → application → domain`, `infrastructure → domain`.
`domain` не импортирует FastAPI, httpx, Celery и не открывает сессии БД (кроме
декларативных SQLAlchemy-моделей — см. компромисс ниже).

| Слой | Путь | Что |
|---|---|---|
| Domain | `app/domain/` | чистая логика: `constants`, `enums`, `errors` (+HTTP `status_code`/`detail`), `values`, `content` (Markdown/секреты/diff), `templates` (sandboxed Jinja2), `policies` (fingerprint, supersede, commit message) |
| Domain (persistence) | `app/domain/models/` | SQLAlchemy-сущности по агрегатам: `base`, `settings`, `template`, `provider`, `generation`, `push_event`, `llm_cache`; `Base` + фабрики колонок |
| Domain (VO) | `app/domain/value_objects/` | `LlmConfig`, `LlmResponse` |
| Domain (generation parts) | `app/domain/models/generation.py` | `ReadmeGeneration` (id/service/branch/version/sources/created_*) + 1:1 таблицы `GenerationExecution`, `GenerationDocument`, `GenerationTemplateSnapshot`, `GenerationLlmSnapshot`, `GenerationReview`, `GenerationCommit` (PK/FK `generation_id`, `ON DELETE CASCADE`) |
| Application | `app/application/dto/` | Pydantic DTO по агрегатам, camelCase-alias, валидаторы |
| Application | `app/application/mappers.py` | entity → DTO |
| Application | `app/application/services/` | use cases — классы по модулям: `GenerationService`, `CommitService`, `ContextService`, `PushService`, `ReviewService`, `SettingsService`, `TemplateService`, `ProviderService`. Зависимости передаются в `__init__` (все обязательные), `AsyncSession` — аргументом метода |
| Infrastructure | `app/infrastructure/persistence/database.py` | async engine, `SessionLocal`, `get_session` |
| Infrastructure | `app/infrastructure/clients/` | `CatalogClient`, `IntegrationClient`, `UserClient` (httpx, retry, маппинг ошибок) |
| Infrastructure | `app/infrastructure/llm/` | `client` (Ollama/OpenAI), `prompts`, `cache` (`llm_cache`) |
| Infrastructure | `app/infrastructure/messaging/` | `audit` (best-effort publisher), `consumer` (SCM push + reconnect) |
| Infrastructure | `app/infrastructure/security/` | `jwt`, `service_token`, `crypto` (AES-256-GCM) |
| Presentation | `app/presentation/api/` | `router.py` (префикс `/readme`), `routers/*` (settings/templates/providers/generations/reviews/push_events), `dependencies` (RBAC, `SessionDep`, UUID, провайдеры сервисов `*ServiceDep`), `errors` (DomainError → `{"code","message"}`) |
| Composition root | `app/container.py` | `Container` собирает граф сервисов и клиентов; `get_container()` — один экземпляр на процесс. Единственное место, где создаются зависимости |
| Bootstrap | `app/main.py`, `app/listener.py`, `app/config.py` | FastAPI app, тонкий entrypoint `python -m app.listener`, pydantic-settings |
| Workers | `app/workers/` | Celery app + `readme.generate` (retry на lock, max 10 × 60 s) |
| Migrations | `alembic/versions/20261023_initial.py`, `20261024_review.py`, `20261028_generation_parts.py` | схема, review-поля, вынос частей генерации в 1:1 таблицы; проверено `alembic upgrade/downgrade` на PostgreSQL 16 |
| Docker | `docker/` | Dockerfile + compose (app/worker/listener/Postgres), `app_network` external |
| Tests | `tests/` | pytest + pytest-asyncio на SQLite; API/routers, generation, listener, commit, token, templates |
| Docs | `docs/uml/` | PlantUML-диаграммы системы: use cases, компоненты, классы, активности, последовательности, состояния, ER, deploy (см. `docs/uml/README.md`) |

**Осознанный компромисс:** application-сервисы работают с `AsyncSession` напрямую
(репозитории/UoW не вводились), поэтому SQLAlchemy-сущности живут в `domain/models`.
Роутеры не содержат бизнес-логики: только HTTP, RBAC и маппинг. Доменные ошибки
несут `status_code`, поэтому HTTP-коды задаются в domain, а рендерятся в
`presentation/api/errors.py`.

## 4. Ключевые механики (не сломать)

### Идентичность и upstream

- Своей таблицы users нет. `require_auth` строит `AuthenticatedUser` из claims.
- Пользовательские API-вызовы в catalog/integration должны получать **исходный**
  `Authorization`; listener/worker минят service-токен (`service_auth_header()`).
- `Action` в audit-service — строгий Kotlin-enum. Значения `readme.*` уже зеркалированы;
  новое значение сначала добавляй в `devgate-audit-service/.../models/Action.kt`,
  иначе consumer упадёт на десериализации. `actorId` — UUID, `createdAt` — `LocalDateTime`
  без offset (нормализуется в `app/infrastructure/messaging/audit.py`).

### Advisory lock и гонки

- Ключ блокировки — `f"{service_id}:{branch}"`, отдельное соединение
  `pg_try_advisory_lock(hashtextextended(...))`; на SQLite блокировка фиктивная (тесты).
- Если lock занят — `GenerationLocked` → Celery retry (60 s, до 10 раз). После исчерпания
  `GenerationService.mark_failed` переводит generation в `failed`, иначе она навсегда останется
  `queued`.
- Listener при push во время `queued/running` ставит target `skipped` с
  `generation_in_progress`, **но обновляет `latest_seen_sha`**. После завершения текущей
  генерации `_maybe_followup_and_dispatch` перечитывает настройки (важно: без refresh
  теряется push, пришедший в конце LLM-вызова), проверяет enabled/ветку/trigger_mode,
  находит `PushEvent` и создаёт follow-up.
- Supersede проверяется дважды: до дорогого сбора контекста и после LLM перед commit;
  при `review_required=true` дополнительно проверяется в approve.
- Перед commit `session.refresh(settings)` + fingerprint (`enabled`, integration, repo,
  branch, output_path, review_required, auto_commit, commit_mode, commit_marker) →
  `stale_settings`.
- `CommitService.commit` использует `generation.branch`, а не текущую ветку настроек.
  `commit_existing_generation`/`retry_generation` отказывают при `branch_changed`.
- `expectedContentSha` = blob SHA, прочитанный при сборе контекста; `null` означает
  «файл должен отсутствовать». Совпадение содержимого — `skipped/no_changes`.
- При `review_required=true` worker ставит `succeeded/pending`, сохраняет
  `original_content`/`base_content` и **не вызывает commit**. `should_commit` действует
  только в legacy-режиме `review_required=false`.
- `approve` выставляет `review_status=approved`, `reviewed_by/at`, затем вызывает
  `commit_existing_generation`. При ошибке commit generation становится
  `failed/commit_failed`, но контент и review-поля сохраняются для повторного approve.
- `PATCH /content` нормализует и валидирует человеческий текст, обновляет `diff`,
  `edited_by/at` и сбрасывает `approved`/`rejected` в `pending`. Нельзя править
  закоммиченную или выполняющуюся генерацию.
- Новая генерация для той же `service_id+branch` переводит все незакоммиченные
  результаты (pending и approved с failed commit) в `superseded`; выполняющаяся старая
  генерация сама проверяет наличие более новой версии перед сохранением результата.
- `GenerationService.commit_existing_generation` и legacy `CommitService.commit` дополнительно блокируют commit,
  если для ветки существует generation с большим `version`.
- Ревьюеры — `ADMIN`, `MANAGER`, `DEVOPS`; настройки и `force` — только `ADMIN`.
- PR-режим пока `skipped/commit_mode_not_supported`.

### Очередь и повторная доставка

- `PushService.process` коммитит БД **до** постановки Celery-задачи; `task_published_at`
  заполняется отдельной сессией. При ошибке publish target → `failed`, исключение
  `TaskPublishError` заставляет listener сделать nack/requeue.
- Повторная доставка ищет событие по `delivery_id`, затем по
  `(integration_id, repo_full_name, ref, after_sha)`. Переопубликовываются только
  generation со статусом `queued` и `task_published_at is None` либо target `failed`.
- Malformed message → reject без requeue; первая ошибка обработки → requeue, вторая
  (redelivered) → reject. Это осознанно, не менять на бесконечный requeue.
- Cooldown считается по последней генерации **любого** триггера; `latest_seen_sha`
  обновляется только при `None`/`generation_in_progress` (чтобы не потерять push).

### LLM, шаблоны, валидация

- Провайдеры: `kind=ollama|openai`; base URL Ollama может быть с `/v1` или без, OpenAI
  дополняется `/v1`. API-ключи в БД шифруются AES-256-GCM, наружу — только маска.
- Без `README_CREDENTIALS_KEY` нельзя создать API-провайдера; Ollama-провайдер без ключа
  работает.
- Ответ кэшируется по SHA-256 `(system prompt, user prompt, provider config)` в
  `llm_cache`; `prompt_hash` сохраняется в generation.
- Всегда валидируется Markdown: один H1, обязательные секции, длина, отсутствие
  секрет-паттернов. При невалидном ответе — один repair-запрос, затем `failed`.
- Jinja2 — `SandboxedEnvironment`, `StrictUndefined`; `include/import` запрещены.
  `fill("инструкция")` оставляет маркер `<!--AI:n-->` для LLM, `render_env()` рендерит
  таблицу имён env без значений. Встроенный шаблон — фолбэк, если пользовательский не
  отрендерился.

### API и ошибки

- Все ответы — camelCase (`alias_generator=to_camel`); вход принимает и snake_case.
- `presentation/api/errors.py` отдаёт `{"code","message"}` для HTTP/валидации/необработанных ошибок.
- Невалидный UUID в пути → 400; битый/протухший JWT → 401; нет роли → 403.
- `GET /readme/services/{id}/readme` возвращает только **закоммиченный** README
  (`succeeded/committed` или `skipped/no_changes`), не pending-review.
- `GET /readme/health` публичный; `/readme/ready` проверяет PostgreSQL и RabbitMQ.
- nginx **не срезает** префикс `/readme`: FastAPI роуты и docs уже с префиксом,
  `root_path` не задавать.

## 5. Грабли

1. **Не потеряй `latest_seen_sha`**: follow-up обязан перечитать настройки из БД.
2. **Не используй `settings.branch` для commit** — только `generation.branch`; иначе
   смена ветки в настройках отправит draft в другую ветку.
3. **Не делай `status=succeeded` для no_changes** — по плану это `skipped/no_changes`.
4. **Не добавляй `Action` без зеркалирования** в audit-service.
5. **SQLite + PostgreSQL UUID**: тестовые UUID с полностью цифровыми hex-строками могут
   превратиться в float из-за affinity SQLite. В тестах используй UUID с буквами.
6. **pytest fixture `session_factory`**: `SessionLocal` патчится в модулях
   `application/services/generation_service.py` и `push_service.py`; не импортируй его
   «заново» внутри тестов.
7. **`pydantic.mypy` доступен, SQLAlchemy plugin — нет**; не добавляй его в `pyproject.toml`.
8. В Docker `env_file: ../.env` используется всеми контейнерами, а compose environment
   переопределяет хосты на имена `app_network`; `.env.example` — для локального запуска.
9. Postgres в k8s создаёт `devgate_readme` только на свежем volume; существующий кластер
   требует `CREATE DATABASE devgate_readme`.
10. GitLab commit ещё не реализован (501) — не считать это багом readme-сервиса.
11. **Не коммить pending-review.** `review_required=true` означает, что commit возможен
    только после `review_status=approved`; старый `auto_commit`/`commit_requested` в этом
    режиме игнорируется.
12. **Правка после approve сбрасывает approve.** Не сохраняй `reviewed_by/at` при
    изменении `content`, иначе можно закоммитить текст, который никто не одобрял.
13. **Pending review и follow-up**: новая генерация делает старую pending или
    approved-failed `superseded`; наличие generation с большим `version` блокирует commit,
    поэтому approve старой должен вернуть 409, а не закоммитить устаревший README.
14. **Ревью-поля в API**: `GenerationSummary` обязан отдавать `reviewStatus`, иначе
    фронт не покажет бейдж и действия ревью.
15. **`ReadmeGeneration` — только ядро**. Состояние живёт в 1:1 таблицах и доступно через
    relationship'ы: `generation.execution.*`, `generation.document.*` (может быть `None`),
    `generation.template.*`, `generation.llm.*`, `generation.review.*`, `generation.commit.*`.
    Плоских колонок `status`/`content`/`review_status` больше нет — SQL-фильтры идут через
    `*.has(...)` или `join(...)` по child-таблицам, а bulk-обновления — по самим таблицам.
    При создании `ReadmeGeneration` обязательны `execution`, `review`, `commit`; `document`,
    `template`, `llm` опциональны. Не присваивай relationship после `session.refresh()` без
    необходимости: refresh перечитывает и сбрасывает незакоммиченные изменения child-строк.

## 6. Тесты и проверки

```bash
.venv/bin/ruff check app tests alembic
.venv/bin/ruff format --check app tests alembic
.venv/bin/mypy app
.venv/bin/python -m pytest -q
```

Сейчас 43 теста (32 исходных + 11 на новые роутеры): API (settings/templates/providers/push-events), manual generation,
validation failure, review (edit/reject/approve, RBAC, supersede), listener
(dedupe/skip/disabled/branch/bot marker), commit (no_changes/success/conflict/review gate),
service-token claims. `tests/conftest.py` поднимает SQLite in-memory,
`Base.metadata.create_all`, подменяет `require_auth` на ADMIN и глушит audit.
Новый код слоёв покрыт `tests/test_routers.py` (чтение README, list/detail/diff, retry,
validate, фильтры push-events, RBAC, 400 на битый UUID).
PostgreSQL-миграция проверяется отдельно через `alembic upgrade head` (см. README).

## 7. Что осталось (Phase 2 / backlog)

- PR-режим (`commit_mode=pull_request`) и GitLab commit (сейчас 501).
- architecture/API/runbook kinds, отдельные шаблоны и обязательные секции.
- Team-scoped ревью (MANAGER/DEVOPS только для своей команды) — сейчас роли ревьюят любой
  сервис.
- E2E-прогон реального webhook → listener → Celery → LLM → review → approve → commit.
- Крона/beat не нужна: триггеры — push и ручной запуск.
