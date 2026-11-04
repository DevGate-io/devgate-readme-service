import asyncio
import logging
from typing import Any

import aio_pika
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.config import get_settings
from app.infrastructure.persistence.database import engine
from app.presentation.api.errors import register_exception_handlers
from app.presentation.api.router import router as readme_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

logger = logging.getLogger(__name__)

app = FastAPI(
    title="DevGate README Service",
    version="0.1.0",
    docs_url="/readme/docs",
    redoc_url="/readme/redoc",
    openapi_url="/readme/openapi.json",
)
app.include_router(readme_router)
register_exception_handlers(app)


@app.get("/health", tags=["health"], include_in_schema=False)
@app.get("/readme/health", tags=["health"])
async def health() -> dict[str, Any]:
    return {"status": "ok", "service": "devgate-readme-service", "version": "0.1.0"}


@app.get("/readme/ready", tags=["health"])
async def ready() -> JSONResponse:
    checks: dict[str, str] = {}
    status_code = 200
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - readiness must report, not raise
        logger.warning("Readiness database check failed: %s", exc)
        checks["database"] = "failed"
        status_code = 503

    cfg = get_settings()
    try:
        async with asyncio.timeout(3):
            rabbit_connection = await aio_pika.connect_robust(cfg.amqp_url)
            await rabbit_connection.close()
        checks["rabbitmq"] = "ok"
    except Exception as exc:  # noqa: BLE001
        logger.warning("Readiness RabbitMQ check failed: %s", exc)
        checks["rabbitmq"] = "failed"
        status_code = 503

    return JSONResponse(
        status_code=status_code,
        content={"status": "ok" if status_code == 200 else "degraded", "checks": checks},
    )
