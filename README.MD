# devgate-readme-service

Генератор README для каталога DevGate. Сервис хранит настройки документации на уровне
сервиса, собирает контекст из каталога и репозитория, генерирует Markdown через LLM,
показывает diff/историю, отправляет результат на человеческое ревью и только после
одобрения коммитит его обратно в Git через `devgate-integration-service`.
README — MVP; architecture/API/runbook остаются Phase 2 в этом же сервисе (отдельного
techdocs-сервиса нет).

Python 3.12 · FastAPI · SQLAlchemy 2 (async) + PostgreSQL 16 · Alembic · Celery · RabbitMQ
(`scm.events`) · httpx · Jinja2 · PyJWT · aio-pika. Порт **8091**, PostgreSQL **5443**,
база `devgate_readme`, gateway-префикс `/readme`.

## Как это работает

```text
GitHub/GitLab push
  → POST /integrations/{id}/webhook         (integration-service)
  → RabbitMQ scm.events / scm.push
  → readme.listener                          (dedupe, настройки, cooldown)
  → Celery readme.generate                   (advisory lock на service_id:branch)
      ├── catalog-service: сервис/проект/команда
      ├── integration-service: tree, манифесты, README, коммиты
      ├── LLM: Ollama или OpenAI-compatible API
      ├── валидация Markdown и Jinja2-шаблона
      └── review_status=pending                (commit не создаётся)

Ревьюер (ADMIN / MANAGER / DEVOPS)
  → PATCH /readme/generations/{id}/content     (опционально правит Markdown)
  → POST  /readme/generations/{id}/approve     (одобряет)
      └── integration-service: commit README (optimistic lock)
```

Настройки по умолчанию: `enabled=false`, ветка `main`, путь `README.md`, маркер
`[devgate-readme]`, `review_required=true`, `auto_commit=true`, `trigger_mode=every_push`,
cooldown 120 секунд. При включённом ревью `auto_commit` не действует: коммит создаётся
только после `approve`. Пока настройки не сохранены, push-события не создают генерацию.

### Защита от зацикливания

- Commit message содержит настраиваемый маркер и уникальный `[gen:<uuid>]`; listener
  игнорирует push, в котором встречается маркер.
- Push с `after == last_commit_sha`, bot-автор и удаление ветки также пропускаются.
- Дедупликация по `delivery_id`/`(integration, repo, ref, after)`; повторная доставка
  переопубликовывает только ещё не поставленную задачу.
- Фильтр ветки, `trigger_mode` (`every_push` / `relevant_changes` / `manual`), cooldown.
- Advisory lock PostgreSQL сериализует генерации одного `service_id:branch`.
- Более новый push вытесняет выполняющуюся генерацию (`skipped/superseded`) и ставит
  follow-up по `latest_seen_sha`.
- Перед commit настройки перечитываются; изменение цели, ветки, `review_required`,
  auto-commit или отключение сервиса даёт `skipped/stale_settings` без записи в Git.
- `expectedContentSha` защищает от перезаписи README, изменённого во время работы LLM
  или ревью; `null` означает «файла ещё нет». Совпавший контент даёт `skipped/no_changes`.
- Новая генерация по той же ветке переводит старый незакоммиченный результат
  (`pending` или `approved` с ошибкой commit) в `superseded`; одобрить устаревшую версию
  нельзя. Approve/commit дополнительно проверяет, что для этой ветки нет generation
  с большим `version`.
- При `review_required=true` worker не коммитит вообще: коммит инициирует только
  `POST /generations/{id}/approve`, который повторно проверяет ветку и supersede.

## Архитектура

Сервис разделён на слои (зависимости направлены внутрь, `domain` не знает про HTTP и БД-сессии,
`application` не импортирует `infrastructure` — только порты):

| Слой | Каталог | Содержимое |
|---|---|---|
| Domain | `app/domain/` | агрегаты с поведением (`domain/models/`: переходы статусов генерации, правила ревью/коммита, политики настроек), `MarkdownValidator`, `ReadmeTemplateEngine` (sandboxed Jinja2), ошибки, enum'ы, value objects |
| Application | `app/application/` | порты (`ports/`: репозитории + Unit of Work, LLM, аудит, очередь, блокировки, шлюзы), DTO, мапперы и use cases по пакетам: `generation/`, `commit/`, `context/`, `push/`, а также review/settings/template/provider-сервисы |
| Infrastructure | `app/infrastructure/` | адаптеры портов: SQLAlchemy UoW и репозитории, advisory lock, HTTP-клиенты catalog/integration/user, LLM-адаптеры (Ollama, OpenAI-compatible) за `LlmGateway`, RabbitMQ (audit/push), Celery-очередь, JWT/service-токен, AES-256-GCM |
| Presentation | `app/presentation/api/` | FastAPI-роутеры по агрегатам, зависимости (контейнер, UoW, RBAC), обработчики доменных ошибок → `{"code","message"}` |
| Bootstrap | `app/container.py`, `app/main.py`, `app/listener.py`, `workers/` | composition root (единственное место сборки зависимостей), фабрика приложения, entrypoint listener'а, Celery-задачи |

Application-сервисы получают зависимости через конструктор (их собирает `Container`), а
`UnitOfWork` — аргументом метода; SQL живёт только в репозиториях. Роутеры содержат только
HTTP/RBAC/маппинг.

## API

Все бизнес-роуты находятся под `/readme`. Swagger UI — `/readme/docs`,
OpenAPI — `/readme/openapi.json`, Redoc — `/readme/redoc`.

| Метод | Путь | Доступ | Назначение |
|---|---|---|---|
| GET | `/readme/health` | публичный | liveness |
| GET | `/readme/ready` | публичный | PostgreSQL + RabbitMQ |
| GET | `/readme/metrics` | без JWT, закрыт на gateway | Prometheus: генерации, длительность, LLM, ошибки commit, push, очередь |
| GET | `/readme/services/{serviceId}/settings` | authenticated | настройки; без строки — `configured=false` + дефолты |
| PUT | `/readme/services/{serviceId}/settings` | ADMIN | upsert настроек |
| GET | `/readme/services/{serviceId}/readme` | authenticated | последний **закоммиченный** README |
| GET | `/readme/services/{serviceId}/generations` | authenticated | история · `?limit=20&offset=0` (max 100); общее количество — заголовок `X-Total-Count` |
| GET | `/readme/generations/{id}` | authenticated | content, originalContent, diff, review, sources, commit |
| GET | `/readme/generations/{id}/diff` | authenticated | unified diff (`text/plain`) |
| GET | `/readme/generations/{id}/events` | authenticated | журнал событий генерации · `?limit=200` (max 500) |
| POST | `/readme/services/{serviceId}/generate` | authenticated; `force` — ADMIN | ручная генерация; результат уходит на ревью |
| POST | `/readme/generations/{id}/cancel` | автор или ADMIN | отменить queued/running, в том числе зависший запуск; 204, повторная отмена — 204, завершённая генерация — 409 |
| POST | `/readme/generations/{id}/retry` | ADMIN | повтор failed/skipped-генерации |
| PATCH | `/readme/generations/{id}/content` | reviewer | редактировать Markdown; сбрасывает решение в pending |
| POST | `/readme/generations/{id}/approve` | reviewer | одобрить и закоммитить README |
| POST | `/readme/generations/{id}/reject` | reviewer | отклонить с комментарием |
| POST | `/readme/generations/{id}/commit` | reviewer, deprecated | alias для `approve`; ревью всё равно проверяется |
| GET | `/readme/templates` | authenticated | активные шаблоны; ADMIN — `?include_inactive=true` |
| GET | `/readme/templates/{id}` | authenticated | шаблон целиком |
| POST | `/readme/templates` | ADMIN | создать шаблон |
| PUT/PATCH | `/readme/templates/{id}` | ADMIN | изменить шаблон |
| DELETE | `/readme/templates/{id}` | ADMIN | мягко деактивировать |
| POST | `/readme/templates/validate` | ADMIN | проверить Jinja2-синтаксис |
| GET | `/readme/llm/providers` | ADMIN | провайдеры (ключ только маской); `?include_inactive=true` |
| GET | `/readme/llm/providers/{id}` | ADMIN | провайдер |
| POST | `/readme/llm/providers/discover-models` | ADMIN | получить список ID моделей через API провайдера |
| POST | `/readme/llm/providers` | ADMIN | создать (ключ шифруется AES-256-GCM) |
| PUT/PATCH | `/readme/llm/providers/{id}` | ADMIN | изменить / заменить / очистить ключ |
| DELETE | `/readme/llm/providers/{id}` | ADMIN | мягко деактивировать |
| POST | `/readme/llm/providers/{id}/test` | ADMIN | тестовый запрос к модели |
| GET | `/readme/push-events` | ADMIN | debug-лог webhook-ов · `?repo=&serviceId=&status=` |

Ручная генерация принимает `{branch?, templateId?, providerId?, force?}`.
`branch` в MVP не может отличаться от сохранённой ветки; `force=true` разрешён только
ADMIN и позволяет запустить генерацию при `enabled=false`.
Ревью-эндпоинты доступны ролям `ADMIN`, `MANAGER`, `DEVOPS`; настройки — только `ADMIN`.
Legacy-поле `commit=true` при `review_required=true` возвращает 409.
Ошибки отдаются как `{"code": "...", "message": "..."}`; невалидный UUID → 400,
битый/протухший JWT → 401, нехватка роли → 403.

### Статусы

```text
status:        queued → running → succeeded | failed | skipped | cancelled
review_status: none | pending → approved | rejected
                        └────→ superseded
commit_status: none → pending → committed | failed | skipped
```

- `succeeded + pending + none` — README ждёт ревью, в Git ничего не записано.
- `succeeded + approved + committed` — README одобрен и закоммичен.
- `failed + approved + failed` — коммит не удался; можно отредактировать текст или
  повторить approve.
- `skipped + superseded + skipped` — появилась более новая генерация; коммит запрещён.

Частые `skip_reason`: `no_changes`, `superseded`, `stale_settings`, `disabled`,
`other_branch`, `manual_only`, `no_relevant_changes`, `cooldown`, `bot_commit`, `bot_actor`,
`own_commit`, `branch_deleted`, `commit_mode_not_supported`, `generation_not_ready`,
`commit_in_progress`, `review_required`.

## Аутентификация

JWT HS256 с общим для монорепо `JWT_SECRET_BASE64`; claims `sub`, `userId`, `role`.
Listener и Celery worker не имеют пользовательской сессии: они минят service-токен
(`readme-worker@devgate.local`, system UUID `00000000-0000-0000-0000-000000000000`,
роль `ADMIN`, без `aud`) и ходят в catalog/integration/user-service от его имени.
Публичный webhook принимает только integration-service; readme-сервис слушает RabbitMQ.

## Конфигурация

Основные переменные (полный список — `.env.example`):

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `POSTGRES_HOST/PORT/DB/USERNAME/PASSWORD` | `localhost` / `5443` / `devgate_readme` / `postgres` | БД |
| `JWT_SECRET_BASE64` | — | общий секрет DevGate |
| `RABBITMQ_HOST/PORT/USERNAME/PASSWORD` | `localhost` / `5672` / `guest` | брокер |
| `SCM_EXCHANGE` / `SCM_ROUTING_KEY` / `SCM_QUEUE` | `scm.events` / `scm.push` / `readme.scm.push` | контракт push-событий |
| `CATALOG_SERVICE_URL` / `INTEGRATION_SERVICE_URL` / `USER_SERVICE_URL` | локальные порты 8084/8083/8081 | upstream |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` | `json` — строка на запись с `generation_id`, `service_id`, `stage`, `duration_ms`; `text` — для локального запуска |
| `README_CREDENTIALS_KEY` | — | base64 32 байта для AES-256-GCM ключей провайдеров |
| `LLM_DEFAULT_PROVIDER` | `ollama` (в k8s — `openai`) | `ollama` или `openai`; провайдеры обычно задаются в настройках `/settings/llm` |
| `LLM_OLLAMA_BASE_URL` / `LLM_OLLAMA_MODEL` | `http://localhost:11434` / qwen2.5-coder | локальная LLM |
| `LLM_API_BASE_URL` / `LLM_API_MODEL` / `LLM_API_KEY` | OpenAI-compatible | fallback-провайдер |
| `README_COMMIT_AUTHOR_NAME/EMAIL` | `DevGate` / `devgate@devgate.local` | автор коммита |
| `README_SERVICE_TOKEN_TTL_S` | `3600` | TTL service-токена |

В карточке провайдера `model` задаёт модель по умолчанию, а `models` содержит список
сохранённых моделей. Каталог загружается через `GET …/v1/models` для OpenAI-compatible
`GET …/v1/models` для Anthropic и `GET …/api/tags` для Ollama. Можно также добавить ID вручную. Наличие модели
в каталоге само по себе не подтверждает доступ к генерации.

В настройках README поле `model` выбирает модель указанного провайдера для авто и
ручной генерации. Ручной запуск может её переопределить. Если модель нигде не
выбрана явно, используется модель провайдера по умолчанию.

Поле `apiKeyHeader` задаёт имя заголовка, например `x-api-key`. В этом режиме DevGate
отправляет ключ как значение заголовка без префикса `Bearer` в запросах каталога,
проверки подключения и генерации. Если поле пустое, OpenAI-compatible использует
`Authorization: Bearer …`, Anthropic использует `x-api-key`, а Ollama обращается к API без ключа.

Поле `chatPath` переопределяет путь запроса генерации. Оно добавляется к Base URL,
включая его префикс. Каталог моделей и проверка подключения используют стандартный путь
выбранного типа. Anthropic отправляет запросы через Messages API и добавляет
`anthropic-version: 2023-06-01`. Для прокси PurpleSchool укажите тип `anthropic`,
Base URL `https://app.purpleschool.ru/api-v2/public/ai-proxy/anthropic`,
путь генерации `/v1/messages` и заголовок `x-api-key`.

Провайдеры из БД имеют приоритет над env; ключи API в БД шифруются
`README_CREDENTIALS_KEY` и наружу возвращаются только маской. Без ключа шифрования
создать API-провайдера нельзя.

## Локальная разработка

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env        # отредактировать как минимум JWT_SECRET_BASE64
make migrate                # alembic upgrade head

make dev                    # uvicorn :8091 --reload
make worker                 # celery worker, concurrency=1
make listener               # RabbitMQ consumer
make test                   # pytest (SQLite)
make lint                   # ruff check + format --check
make typecheck              # mypy --strict app
make up                     # docker compose: postgres/app/worker/listener
```

Для локального запуска `.env.example` указывает на `localhost` (Postgres 5443, RabbitMQ 5672,
Ollama 11434). Docker compose переопределяет хосты на имена контейнеров `app_network`.
Перед `make up` нужен `docker network create app_network` и RabbitMQ из `docker/broker`.

Проверка миграции на PostgreSQL:

```bash
createdb -h localhost -U postgres --template=template0 devgate_readme_test
POSTGRES_DB=devgate_readme_test .venv/bin/alembic upgrade head
POSTGRES_DB=devgate_readme_test .venv/bin/alembic check
```

## Коммуникация

| Куда | Когда | Как |
|---|---|---|
| catalog-service :8084 | контекст сервиса/проекта | REST, service JWT |
| integration-service :8083 | tree, contents, commits, commit | REST, service JWT |
| user-service :8081 | команда-владелец | REST, service JWT |
| `scm.events` RabbitMQ | вход push-событий | aio-pika, direct, durable |
| `audit.exchange` RabbitMQ | `readme.generated` / `readme.generation.failed` / `readme.review.*` / CRUD-события | aio-pika, best-effort |
| Ollama :11434 или OpenAI-compatible | генерация | HTTP |

Значения `Action` (`readme.generated`, `readme.generation.failed`,
`readme.review.requested/edited/approved/rejected`,
`readme.template.created/updated/deleted`, `readme.settings.updated`) добавлены в строгий enum
`devgate-audit-service/src/main/kotlin/com/devgate/audit/models/Action.kt`. Деплой
audit-service и readme-service — **парой**.

## Ограничения MVP

- Один output path (`README.md`) и одна ветка на сервис; architecture/API/runbook — Phase 2.
- Ревью включено по умолчанию; `review_required=false` + `auto_commit=true` — legacy-режим.
- Прямой commit после approve; PR-режим возвращает `skipped/commit_mode_not_supported`.
- Просмотр текущего README показывает только закоммиченный текст; pending-review виден
  в истории генераций.
- GitHub — чтение и запись; GitLab commit отвечает `501 NOT_IMPLEMENTED` до Phase 2
  (push-события GitLab уже принимаются).
- Нет отдельного планировщика: триггеры — push и ручной запуск.
- Полный текст README хранится только в PostgreSQL; PVC/FS не используются.
