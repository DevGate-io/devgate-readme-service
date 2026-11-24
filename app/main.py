"""FastAPI application factory."""

import logging

from fastapi import FastAPI

from app.presentation.api.errors import register_exception_handlers
from app.presentation.api.router import router as readme_router
from app.presentation.api.routers import health
from app.presentation.api.routers.health import SERVICE_VERSION

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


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
    register_exception_handlers(application)
    return application


app = create_app()
