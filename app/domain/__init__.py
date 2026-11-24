"""Domain layer: business rules, entities and value objects.

Nothing in this package may import FastAPI, httpx, Celery, configuration,
the application layer or infrastructure adapters. The only deliberate exception
is ``app.domain.models``: those SQLAlchemy mappings *are* the persistence
representation of the aggregates, and they also carry the aggregate behaviour
(state transitions, review/commit guards). Repositories behind the application
ports load and store them.
"""
