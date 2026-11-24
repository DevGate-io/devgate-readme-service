"""Route modules grouped by aggregate."""

from app.presentation.api.routers import (
    generations,
    health,
    providers,
    push_events,
    reviews,
    settings,
    templates,
)

__all__ = [
    "generations",
    "health",
    "providers",
    "push_events",
    "reviews",
    "settings",
    "templates",
]
