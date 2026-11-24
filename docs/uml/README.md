# UML-диаграммы devgate-readme-service

Исходники в формате [PlantUML](https://plantuml.com/) — описывают систему целиком
(без разбивки на слои). Каждый файл самодостаточен и рендерится в PNG/SVG.

| Файл | Тип | Что показывает |
|---|---|---|
| `01-usecases.puml` | Use case | Роли (MEMBER, ADMIN, MANAGER/DEVOPS) и варианты использования: генерация, ревью, настройки, шаблоны, провайдеры |
| `02-components.puml` | Компонентная | Внутренние компоненты сервиса и его связи с gateway, RabbitMQ, PostgreSQL, catalog/integration/user, LLM, audit |
| `03-class.puml` | Классов | Сущности домена, их поведение (методы агрегатов) и связи: конфигурация сервиса, агрегат генерации (ядро + 6 таблиц-частей), SCM-события |
| `04-activity-generation.puml` | Активностей | Сквозной поток: push → listener → генерация в воркере → ревью → commit (swimlanes по участникам) |
| `05-sequence-push.puml` | Последовательности | Приём SCM-push: webhook, RabbitMQ, дедупликация, оценка настроек, постановка генерации в Celery |
| `06-sequence-generation.puml` | Последовательности | Работа воркера: advisory lock, сбор контекста, шаблон, LLM и кэш, валидация Markdown, commit-gate, follow-up |
| `07-sequence-commit.puml` | Последовательности | Commit-back через integration-service: optimistic `expectedContentSha`, маппинг ошибок, аудит |
| `08-sequence-review.puml` | Последовательности | REST-сценарии: ручной запуск, чтение README/истории/diff, правка текста, approve, reject |
| `09-state-generation.puml` | Состояний | Жизненный цикл генерации: `status` + `review_status` + `commit_status` и правила переходов |
| `10-er.puml` | ER | Схема БД `devgate_readme`: 13 таблиц (+ внешняя сущность `catalog-service`), FK и логические (opaque) связи |
| `11-deploy.puml` | Развёртывания | Docker/k8s: gateway, app, worker, listener, PostgreSQL, RabbitMQ, внешние сервисы |
| `12-class-services.puml` | Классов | Сервисы приложения, порты (`application/ports`) и их адаптеры; стратегии (`DependencyParser`, `CommandDetector`, `HttpLlmAdapter`), исключения-исходы `StepFailed`/`StepSkipped`, composition root |

## Как рендерить

```bash
# PNG рядом с исходниками
plantuml docs/uml/*.puml

# SVG в отдельный каталог
plantuml -tsvg -o build/uml docs/uml/*.puml
```

Без установленного PlantUML:

```bash
java -jar plantuml.jar -tpng -o build/uml docs/uml/*.puml
```

Или вставить содержимое файла в онлайн-редактор <https://www.plantuml.com/plantuml/uml/>.

## Обозначения

- Диаграмма классов: цвет — принадлежность к группе сущностей (голубой — конфигурация,
  песочный — агрегат генерации, зелёный — SCM-события), маркеры `PK` / `FK` / `UQ`
  в полях — ключи и ограничения. После разделителя `--` перечислены ORM-связи
  (`relationship`) и табличные ограничения: `ReadmeGeneration` ссылается на шесть частей,
  каждая часть — обратно на `ReadmeGeneration`.
- Связи на диаграмме классов: `◆—` композиция (дочерняя строка удаляется вместе
  с генерацией, `ON DELETE CASCADE`), `→` FK (`ON DELETE SET NULL`),
  `⇢` логическая ссылка по UUID без FK-ограничения.
- Роли: `MEMBER` — любой аутентифицированный, `ADMIN` — запись и администрирование,
  `MANAGER` / `DEVOPS` — ревью сгенерированного README.
