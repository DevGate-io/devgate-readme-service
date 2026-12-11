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
scm.events/scm.push → app/listener.py → infrastructure/messaging/consumer.py (ScmPushConsumer)
  → application/services/push/: PushService → PushTargetPlanner (PushTriggerPolicy) → PushEvent/PushEventTarget
  → GenerationDispatcher → Celery readme.generate (app/workers/tasks.py)
  → application/services/generation/: GenerationRunner (advisory lock) → GenerationPipeline:
      supersede → ContextService → ReadmeComposer (template → prompt → LlmReadmeWriter → validate)
      → DraftFinalizer
  → review_status=pending (no commit)
  → presentation/api/routers/reviews.py → ReviewService: PATCH content / approve / reject
  → application/services/commit/: CommitGate → CommitService (optimistic commit, expectedContentSha) → audit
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

Зависимости направлены внутрь: `presentation → application → domain`, `infrastructure → application.ports/domain`.
`domain` не импортирует FastAPI, httpx, Celery, `app.config` и не открывает сессии БД (кроме
декларативных SQLAlchemy-моделей — см. ниже). `application` не импортирует `infrastructure`,
`app.config`, SQLAlchemy, httpx, aio-pika и Celery — только `application/ports` (DIP).

| Слой | Путь | Что |
|---|---|---|
| Domain | `app/domain/` | `constants`, `enums`, `errors` (+HTTP `status_code`/`detail`), `values`, `content` (`MarkdownValidator`, normalize/sha/diff), `templates` (`ReadmeTemplateEngine`, sandboxed Jinja2), `secrets` (маскирование) |
| Domain (агрегаты) | `app/domain/models/` | SQLAlchemy-сущности **с поведением**: `ReadmeGeneration` (aggregate root: `queue/start/fail/skip/complete_draft/attach_document/edit_content/approve/reject/begin_commit/mark_committed/...`, guards `review_conflict/ensure_editable/ensure_ready_for_commit`), `ReadmeSettings` (`fingerprint/is_stale_for/should_auto_commit/unprocessed_push_after/cooldown_active/ensure_can_commit/commit_message_for/reconfigure`), `PushEventTarget.sync_with`, `ReadmeTemplate`, `LlmProvider` |
| Domain (generation parts) | `app/domain/models/generation.py` | `ReadmeGeneration` (id/service/branch/version/sources/created_*) + 1:1 таблицы `GenerationExecution`, `GenerationDocument`, `GenerationTemplateSnapshot`, `GenerationLlmSnapshot`, `GenerationReview`, `GenerationCommit` (PK/FK `generation_id`, `ON DELETE CASCADE`) |
| Domain (journal) | `app/domain/models/generation_event.py` | `GenerationEvent` — append-only событие прогона (`level`, `code`, `stage`, `message`, `details`) в `readme_generation_events` |
| Domain (VO) | `app/domain/value_objects/` | `LlmConfig` |
| Application (порты) | `app/application/ports/` | Protocol'ы: `UnitOfWork`/`UnitOfWorkFactory` + репозитории по агрегатам, `LlmClient`, `AuditPublisher`/`AuditEvent`, `TaskQueue`, `LockManager`, `GenerationJournal`, `SecretCipher`, `ServiceCredentials`, шлюзы `CatalogGateway`/`TeamDirectory`/`RepositoryReader`/`RepositoryWriter` (ISP) |
| Application | `app/application/dto/`, `mappers.py` | Pydantic DTO (camelCase-alias), entity → DTO |
| Application | `app/application/services/generation/` | `GenerationOrder` (что генерировать), `GenerationFactory` (версия + supersede), `GenerationDispatcher` (Celery + `task_published_at`), `GenerationRunner` (lock, internal failure, `mark_failed`), `GenerationPipeline` (один прогон), `SqlGenerationJournal` (append-only журнал), `TemplateResolver`/`ProviderResolver`, `ReadmeComposer` + `ReadmePromptBuilder` + `LlmReadmeWriter` (кэш/LLM/валидация/repair), `DraftFinalizer`, `GenerationOutcomes` (fail/skip + push target + аудит), `FollowUpScheduler`, `ManualGenerationService`, `GenerationQueryService`; ранние выходы — исключения `StepFailed`/`StepSkipped`, которые сами себя записывают |
| Application | `app/application/services/commit/` | `CommitService` (optimistic commit), `CommitGate` (approve → commit, все проверки) |
| Application | `app/application/services/context/` | `ContextService` (оркестратор) + `CatalogContextLoader`, `RepositoryContextLoader`, `ContextFileSelector`, `ContextFileFetcher`, `RepositoryAnalyzer`; стратегии `DependencyParser` (по экосистеме) и `CommandDetector` (по build-инструменту) |
| Application | `app/application/services/push/` | `PushService`, `PushTargetPlanner`, `PushTriggerPolicy` (+`BotIdentity`, `RelevantChangesFilter`), `PushEventQueryService` |
| Application | `app/application/observability.py`, `metrics.py`, `services/metrics.py` | `log_context(**поля)`/`log_stage` на contextvars (stdlib, без infrastructure); read-модель метрик и `MetricsService` поверх `uow.metrics` |
| Application | `app/application/services/*.py` | `ReviewService`, `SettingsService`, `TemplateService`, `ProviderService`, `AuditTrail` (форма payload всех `readme.*`) |
| Infrastructure | `app/infrastructure/persistence/` | `Database` (engine + sessionmaker, ping), `SqlAlchemyUnitOfWork`/`Factory` (IntegrityError → `PersistenceConflictError`), `repositories/` (весь SQL), `AdvisoryLockManager` |
| Infrastructure | `app/infrastructure/clients/` | `CatalogClient`, `IntegrationClient`, `UserClient` (httpx, retry, маппинг ошибок; base URL/timeout — в конструктор) |
| Infrastructure | `app/infrastructure/llm/` | `HttpLlmAdapter` (retry, template method) → `OllamaAdapter`, `OpenAiCompatibleAdapter`; `LlmGateway` выбирает адаптер по `kind` |
| Infrastructure | `app/infrastructure/messaging/` | `RabbitAuditPublisher` (best-effort), `ScmPushConsumer` (reconnect), `CeleryTaskQueue`, `BrokerProbe` |
| Infrastructure | `app/infrastructure/observability/` | `JsonFormatter` (одна JSON-строка на запись + контекст + редакция секретов), `configure_logging` (идемпотентно; вызывается в API, worker через сигнал `setup_logging`, listener) |
| Infrastructure | `app/infrastructure/security/` | `AccessTokenDecoder`, `JwtSecret`, `ServiceTokenIssuer`, `AesGcmSecretCipher` |
| Presentation | `app/presentation/api/` | `router.py` (префикс `/readme`), `routers/*` (settings/templates/providers/generations/reviews/push_events/health/metrics), `prometheus.py` (рендер text-формата), `dependencies` (`provide_container`, `UnitOfWorkDep`, RBAC, UUID, `*Dep` сервисов), `errors` (DomainError → `{"code","message"}`) |
| Composition root | `app/container.py` | `Adapters` (все реализации портов, `Adapters.from_settings`) + `Container` (сборка use cases); `get_container()` — один экземпляр на процесс. Единственное место, где создаются зависимости и читается `Settings` |
| Bootstrap | `app/main.py` (`create_app`), `app/listener.py`, `app/config.py` | FastAPI app, тонкий entrypoint `python -m app.listener`, pydantic-settings |
| Workers | `app/workers/` | Celery app + `readme.generate` → `GenerationRunner` (retry на lock, max 10 × 60 s) |
| Migrations | `alembic/versions/20261023_initial.py`, `20261024_review.py`, `20261028_generation_parts.py`, `20261211_generation_events.py` | схема, review-поля, вынос частей генерации в 1:1 таблицы, журнал событий; проверено `alembic upgrade/downgrade` на PostgreSQL 16 |
| Docker | `docker/` | Dockerfile + compose (app/worker/listener/Postgres), `app_network` external |
| Tests | `tests/` | pytest + pytest-asyncio на SQLite; тестовый `Container` с фейковыми адаптерами |
| Docs | `docs/uml/` | PlantUML-диаграммы системы: use cases, классы (сущности и сервисы/порты), deploy (см. `docs/uml/README.md`) |

**Принципы:** сервисы получают все зависимости в `__init__` (обязательные, абстракции из
`ports`), request-scoped `UnitOfWork` — аргументом метода, worker/listener-сервисы —
`UnitOfWorkFactory`. SQLAlchemy-сущности остаются в `domain/models` (осознанный компромисс:
отдельного маппинга domain ↔ ORM нет), но изменения состояния — только через их методы.
Роутеры не содержат бизнес-логики: только HTTP, RBAC и маппинг. Доменные ошибки несут
`status_code`, поэтому HTTP-коды задаются в domain, а рендерятся в `presentation/api/errors.py`.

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

- Ключ блокировки — `generation.lock_key` = `f"{service_id}:{branch}"`; `AdvisoryLockManager`
  берёт отдельное соединение `pg_try_advisory_lock(hashtextextended(...))`; на SQLite
  блокировка фиктивная (тесты).
- Если lock занят — `GenerationLocked` → Celery retry (60 s, до 10 раз). После исчерпания
  `GenerationRunner.mark_failed` переводит generation в `failed`, иначе она навсегда останется
  `queued`.
- Listener при push во время `queued/running` ставит target `skipped` с
  `generation_in_progress`, **но обновляет `latest_seen_sha`**. После завершения текущей
  генерации `FollowUpScheduler.schedule_after` перечитывает настройки (`uow.settings.reload`,
  важно: без этого теряется push, пришедший в конце LLM-вызова), проверяет
  `ReadmeSettings.unprocessed_push_after` (enabled/ветка/trigger_mode), находит `PushEvent`
  и создаёт follow-up.
- Supersede проверяется дважды: до дорогого сбора контекста и после LLM перед commit;
  при `review_required=true` дополнительно проверяется в approve.
- `DraftFinalizer` перед commit делает `uow.refresh(settings)` + `settings.fingerprint()`
  (`enabled`, integration, repo, branch, output_path, review_required, auto_commit,
  commit_mode, commit_marker) → `stale_settings`.
- `CommitService.commit` использует `generation.branch`, а не текущую ветку настроек.
  `CommitGate.commit`/`ManualGenerationService.retry` отказывают при `branch_changed`.
- `expectedContentSha` = blob SHA, прочитанный при сборе контекста; `null` означает
  «файл должен отсутствовать». Совпадение содержимого — `skipped/no_changes`.
- При `review_required=true` worker ставит `succeeded/pending`, сохраняет
  `original_content`/`base_content` и **не вызывает commit**. `should_commit` действует
  только в legacy-режиме `review_required=false`.
- `ReviewService.approve` вызывает `generation.approve()` (`review_status=approved`,
  `reviewed_by/at`), затем `CommitGate.commit`. При ошибке commit generation становится
  `failed/commit_failed`, но контент и review-поля сохраняются для повторного approve.
- `PATCH /content` нормализует и валидирует человеческий текст, обновляет `diff`,
  `edited_by/at` и сбрасывает `approved`/`rejected` в `pending`. Нельзя править
  закоммиченную или выполняющуюся генерацию.
- Новая генерация для той же `service_id+branch` переводит все незакоммиченные
  результаты (pending и approved с failed commit) в `superseded`; выполняющаяся старая
  генерация сама проверяет наличие более новой версии перед сохранением результата.
- `CommitGate.commit` и `CommitService.commit` дополнительно блокируют commit,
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

- Провайдеры: `kind=ollama|openai` — `OllamaAdapter`/`OpenAiCompatibleAdapter` за
  `LlmGateway`; base URL Ollama может быть с `/v1` или без, OpenAI дополняется `/v1`.
  Новый kind = новый подкласс `HttpLlmAdapter`, зарегистрированный в `container.py`.
  API-ключи в БД шифруются AES-256-GCM (`AesGcmSecretCipher`), наружу — только маска.
- Без `README_CREDENTIALS_KEY` нельзя создать API-провайдера; Ollama-провайдер без ключа
  работает.
- Ответ кэшируется по SHA-256 `(prompt version, provider kind/model, system, user)`
  (`ReadmePromptBuilder.hash`) в `llm_cache` через `uow.llm_cache`; `prompt_hash`
  сохраняется в generation **до** LLM-вызова (виден и у упавших прогонов).
- Всегда валидируется Markdown (`MarkdownValidator.validate_generated`): один H1,
  обязательные секции, длина, отсутствие секрет-паттернов. При невалидном ответе — один
  repair-запрос, затем `failed`. Правка ревьюера — `validate_reviewed` (без секций и min).
- Jinja2 (`ReadmeTemplateEngine`) — `SandboxedEnvironment`, `StrictUndefined`; `include/import` запрещены.
  `fill("инструкция")` оставляет маркер `<!--AI:n-->` для LLM, `render_env()` рендерит
  таблицу имён env без значений. Встроенный шаблон — фолбэк, если пользовательский не
  отрендерился.

### Наблюдаемость

- Логи — JSON (`LOG_FORMAT=json`): `timestamp/level/service/logger/message` + поля из
  `log_context` (`generation_id`, `service_id`, `branch`, `trigger`, `version`,
  `delivery_id`, `push_event_id`) + `extra=` (`stage`, `status`, `duration_ms`, `reason`).
  Стадии прогона (`context`, `compose`, `finalize`) пишет `log_stage`. Итог — строка
  `generation finished`. **Не клади в `log_context`/`extra` секреты, промпт, содержимое
  README и файлов репозитория**; `JsonFormatter` дополнительно маскирует Bearer/токены/`api_key=`,
  но это последний рубеж, а не разрешение.
- `/readme/metrics` считает метрики **из БД** на каждый scrape (`SqlAlchemyMetricsRepository`):
  генерации идут в worker, push — в listener, а эндпоинт отдаёт API-процесс, поэтому
  счётчики в памяти до него не доберутся. Следствие: «counters» — это число строк по
  состояниям и они упадут, если когда-нибудь появится retention/очистка истории (Phase 2).
  `prometheus-client` не используется. Эндпоинт без JWT, на gateway закрыт (`return 404`),
  Prometheus ходит напрямую на `devgate-readme-service:8091` (job `readme-service`).
- Дашборд Grafana — `k8s/monitoring/grafana-dashboard-readme.yaml`.

### Журнал генерации

- `GenerationJournal` (`SqlGenerationJournal`) пишет события в `readme_generation_events`
  **best-effort**: отдельный короткий UoW, ошибка записи только логируется и не меняет исход
  генерации. События видны API во время долгого LLM-вызова — в отличие от логов в stdout.
- `journal.stage(id, stage)` пишет `stage_started`/`stage_finished` с `duration_ms`;
  `StepSkipped` внутри этапа даёт `stage_finished` с `aborted: true` и `reason`, а не
  `stage_failed`. Терминальные `failed`/`skipped` пишет `GenerationOutcomes`, `cancelled` —
  `ManualGenerationService`; не дублируй их вручную.
- API: `GET /readme/generations/{id}/events?limit=200` (max 500), 404 для несуществующей
  генерации. Старые генерации без событий отдают пустой список.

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
6. **Тесты собирают `Container` с фейками** (`tests/conftest.py`: `make_container`,
   `container`, `audit`, `task_queue`, `llm`): `Adapters.from_settings()` +
   `dataclasses.replace(database=Database(engine), ...)`. Модульных глобалов
   (`SessionLocal`, `engine`, `publish_audit`, `chat`) больше нет — подменяй адаптер или
   метод класса (`monkeypatch.setattr(GenerationDispatcher, "dispatch", ...)`).
   API-тесты переопределяют `provide_container` и `require_auth`.
7. **`pydantic.mypy` доступен, SQLAlchemy plugin — нет**; не добавляй его в `pyproject.toml`.
8. В Docker `env_file: ../.env` используется всеми контейнерами, а compose environment
   переопределяет хосты на имена `app_network`; `.env.example` — для локального запуска.
9. Postgres в k8s создаёт `devgate_readme` только на свежем volume; на существующем кластере —
   `make -C k8s ensure-dbs`.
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
    При создании `ReadmeGeneration` обязательны `execution`, `review`, `commit` (используй
    `ReadmeGeneration.queue(...)`); `document`, `template`, `llm` опциональны и обновляются
    методами на месте (`snapshot_*`, `attach_document`). Не присваивай relationship после
    `uow.refresh()` без необходимости: refresh перечитывает и сбрасывает незакоммиченные
    изменения child-строк.
16. **Состояние меняют только методы агрегата.** Не пиши `generation.execution.status = ...`
    в сервисах: `fail/skip/complete_draft/approve/reject/edit_content/begin_commit/
    mark_committed/mark_commit_failed`; правила — `review_conflict()/ensure_editable()/
    ensure_ready_for_commit()` и `ReadmeSettings.ensure_can_commit()`.
17. **SQL — только в `infrastructure/persistence/repositories`.** Новый запрос = метод
    Protocol'а в `application/ports/persistence.py` + реализация в репозитории.
18. **Расширение через стратегии (OCP):** новый LLM-провайдер — подкласс `HttpLlmAdapter`;
    новая экосистема манифестов — `DependencyParser`; build-инструмент — `CommandDetector`
    (порядок в `DEFAULT_*` важен: первый язык и первая install-команда побеждают).
19. **RabbitMQ 4.3+ запрещает transient non-exclusive очереди** (`transient_nonexcl_queues`
    denied by default). Celery-очереди pidbox/reply и событий (gossip) по умолчанию именно такие —
    worker уходит в `RestartFreqExceeded` на `Queue.declare`. Поэтому в `celery_app.py`
    `control_queue_exclusive=True` и `event_queue_exclusive=True`; не убирать.
20. **Причина отказа commit берётся из `detail`, а не только из статуса.** integration-service
    отвечает `409` и на устаревший blob (`content_conflict`), и на protected branch
    (`branch_protected`), а лимит GitHub — `503 "GitHub rate limit"`. `CommitService._failure_reason`
    сначала смотрит на код в `detail`; не возвращай проверку «409 → content_conflict» первой.
21. **Порядок правил push-триггера = плану §6.3**: маркер (`bot_commit`) раньше `last_commit_sha`
    (`own_commit`) — вебхук собственного коммита может прийти до того, как sha сохранён.
22. **Контракт `scm.push` закреплён golden-файлом** `tests/fixtures/scm_push_message.json`
    (копия `devgate-integration-service/src/test/resources/contracts/scm-push-message.json`).
    Меняешь поле — меняй оба файла и DTO `ScmPushMessage`.
23. **Журнал не должен ломать генерацию.** `SqlGenerationJournal.record` глотает ошибки БД
    (best-effort) и обрезает `message` до 2000 символов; не добавляй туда содержимое README
    и секреты. Терминальное событие `failed` пишет только `GenerationOutcomes`, иначе в
    журнале появятся дубли.
24. **Pipeline/e2e-тесты используют `RecordingJournal`.** `SqlGenerationJournal` с тестовой
    SQLite нельзя совмещать с параллельной транзакцией: `StaticPool` делит одно соединение.
    Для тестов API журнала — отдельные строки в БД и `session_factory`.

## 6. Тесты и проверки

```bash
.venv/bin/ruff check app tests alembic
.venv/bin/ruff format --check app tests alembic
.venv/bin/mypy app
.venv/bin/python -m pytest -q
```

Сейчас 275 тестов: API (settings/templates/providers/push-events), manual generation,
validation failure + repair, follow-up после push во время генерации, аудит-payload,
review (edit/reject/approve, RBAC, supersede), listener (dedupe/skip/disabled/branch/bot
marker/cooldown), commit (no_changes/success/create/conflict/review gate + причины отказа),
service-token claims; поведение агрегатов (`test_domain.py`), правила push-триггера
(`test_push_policy.py`), сбор контекста и расширяемость стратегий (`test_context.py`),
`LlmGateway`. Добавлено по плану §13: `test_crypto.py` (AES-GCM: чужой ключ, подмена),
`test_auth.py` (JWT 401/403 через настоящую цепочку), `test_llm_adapters.py` (оба адаптера
через `httpx.MockTransport`: retry, таймауты, Retry-After), `test_llm_writer.py` (кэш
hit/miss, repair), `test_clients.py` (upstream-клиенты), `test_consumer.py` (ack/nack/reject),
`test_audit_publisher.py`, `test_health.py` (`/ready`), `test_observability.py` и
`test_metrics.py`, `test_scm_contract.py` (golden-файл контракта с integration-service) и
**`test_e2e_flow.py`** — сквозные сценарии push → draft → edit → approve → commit → webhook
собственного коммита поверх настоящего `Container`, с фейковым GitHub, который проверяет
`expectedContentSha`.
Фикстуры `conftest.py`: `mock_http` (подмена `httpx.AsyncClient` на `MockTransport`),
`sleeps` (без реального ожидания retry), `anonymous_client` (без override `require_auth`),
`json_logs` (все логи теста как JSON).
`tests/conftest.py` поднимает SQLite in-memory, `Base.metadata.create_all`, собирает
тестовый `Container` (запись аудита/очереди, статичный LLM) и подменяет `require_auth` на ADMIN
(`api_client`).
`tests/test_routers.py` — чтение README, list/detail/diff, retry, validate, фильтры
push-events, RBAC, 400 на битый UUID.
PostgreSQL-миграция проверяется отдельно через `alembic upgrade head` (см. README).

## 7. Что осталось (Phase 2 / backlog)

- **Реальный E2E** на окружении с RabbitMQ, GitHub PAT и LLM — по чеклисту плана §13.3
  (сквозные сценарии без внешнего мира покрыты `tests/test_e2e_flow.py`).
- PR-режим (`commit_mode=pull_request`) и GitLab commit (сейчас 501).
- architecture/API/runbook kinds, отдельные шаблоны и обязательные секции.
- Team-scoped ревью (MANAGER/DEVOPS только для своей команды) — сейчас роли ревьюят любой
  сервис.
- Retention/cleanup истории, bulk-генерация по каталогу, роль `SERVICE`/mTLS вместо ADMIN в service-token.
- Крона/beat не нужна: триггеры — push и ручной запуск.
