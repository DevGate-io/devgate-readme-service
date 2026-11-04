DOCKER_COMPOSE = docker compose
DOCKER_DIR = ./docker
COMPOSE_FILE = $(DOCKER_DIR)/compose.yaml

up: down
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) up --build -d

start: down
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) up -d

down:
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) down

logs:
	$(DOCKER_COMPOSE) -f $(COMPOSE_FILE) logs -f --tail=200

dev:
	.venv/bin/uvicorn app.main:app --reload --port 8091

worker:
	.venv/bin/celery -A app.workers.celery_app worker --loglevel=INFO --concurrency=1

listener:
	.venv/bin/python -m app.listener

migrate:
	.venv/bin/alembic upgrade head

test:
	.venv/bin/python -m pytest

lint:
	.venv/bin/ruff check app tests alembic
	.venv/bin/ruff format --check app tests alembic

typecheck:
	.venv/bin/mypy app

fmt:
	.venv/bin/ruff check --fix app tests alembic
	.venv/bin/ruff format app tests alembic
