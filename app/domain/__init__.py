"""Domain layer: business rules, entities and value objects.

Nothing in this package may import FastAPI, httpx, Celery, configuration or
infrastructure adapters. The only deliberate exception is ``app.domain.models``:
those SQLAlchemy mappings *are* the persistence representation of the domain
entities (application services work with ``AsyncSession`` directly, without
repository/UoW ports — see CLAUDE.md §3).
"""
