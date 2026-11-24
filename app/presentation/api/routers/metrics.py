"""Prometheus scrape endpoint (cluster-internal; the gateway does not expose it)."""

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.presentation.api import prometheus
from app.presentation.api.dependencies import MetricsServiceDep, UnitOfWorkDep

router = APIRouter(tags=["health"])


@router.get("/readme/metrics", include_in_schema=False)
async def metrics(service: MetricsServiceDep, uow: UnitOfWorkDep) -> PlainTextResponse:
    snapshot = await service.snapshot(uow)
    return PlainTextResponse(prometheus.render(snapshot), media_type=prometheus.CONTENT_TYPE)
