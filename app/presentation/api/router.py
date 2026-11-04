"""Aggregated API router mounted by the FastAPI application."""

from fastapi import APIRouter

from app.presentation.api.routers import (
    generations,
    providers,
    push_events,
    reviews,
    settings,
    templates,
)

router = APIRouter(prefix="/readme", tags=["readme"])

router.include_router(settings.router)
router.include_router(templates.router)
router.include_router(providers.router)
router.include_router(generations.router)
router.include_router(reviews.router)
router.include_router(push_events.router)

__all__ = ["router"]
