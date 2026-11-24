"""Route modules grouped by aggregate."""

from app.presentation.api.routers import (
    generations,
    health,
    metrics,
    providers,
    push_events,
    reviews,
    settings,
    templates,
)

__all__ = [
    "generations",
    "health",
    "metrics",
    "providers",
    "push_events",
    "reviews",
    "settings",
    "templates",
]
