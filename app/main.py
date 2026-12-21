"""FastAPI application factory."""

from fastapi import FastAPI

from app.config import get_settings
from app.infrastructure.observability import configure_logging
from app.presentation.api.errors import register_exception_handlers
from app.presentation.api.router import router as readme_router
from app.presentation.api.routers import health, metrics
from app.presentation.api.routers.health import SERVICE_VERSION

configure_logging(get_settings().log_level, get_settings().log_format)


def create_app() -> FastAPI:
    application = FastAPI(
        title="DevGate README Service",
        version=SERVICE_VERSION,
        docs_url="/readme/docs",
        redoc_url="/readme/redoc",
        openapi_url="/readme/openapi.json",
    )

    application.include_router(readme_router)
    application.include_router(health.router)
    application.include_router(metrics.router)
    register_exception_handlers(application)

    return application


app = create_app()
