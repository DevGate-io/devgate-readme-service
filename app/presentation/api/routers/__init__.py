"""Route modules grouped by aggregate."""

from app.presentation.api.routers import (
    generations,
    providers,
    push_events,
    reviews,
    settings,
    templates,
)

__all__ = [
    "generations",
    "providers",
    "push_events",
    "reviews",
    "settings",
    "templates",
]
