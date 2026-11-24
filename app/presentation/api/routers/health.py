"""Liveness and readiness probes."""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.presentation.api.dependencies import ContainerDep

logger = logging.getLogger(__name__)

SERVICE_NAME = "devgate-readme-service"
SERVICE_VERSION = "0.1.0"

router = APIRouter(tags=["health"])


@router.get("/health", include_in_schema=False)
@router.get("/readme/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}


@router.get("/readme/ready")
async def ready(container: ContainerDep) -> JSONResponse:
    probes: dict[str, Callable[[], Awaitable[None]]] = {
        "database": container.database.ping,
        "rabbitmq": container.broker_probe.ping,
    }
    checks: dict[str, str] = {}
    for name, probe in probes.items():
        try:
            await probe()
            checks[name] = "ok"
        except Exception as exc:  # noqa: BLE001 - readiness must report, not raise
            logger.warning("Readiness %s check failed: %s", name, exc)
            checks[name] = "failed"

    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ok" if healthy else "degraded", "checks": checks},
    )
