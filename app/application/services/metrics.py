"""Collects the operational metrics snapshot for the scrape endpoint."""

from app.application.metrics import DURATION_BUCKETS_S, MetricsSnapshot
from app.application.ports import UnitOfWork


class MetricsService:
    async def snapshot(self, uow: UnitOfWork) -> MetricsSnapshot:
        metrics = uow.metrics
        queued, running = await metrics.queue_depth()
        return MetricsSnapshot(
            generations=await metrics.generation_counts(),
            durations=await metrics.generation_durations(DURATION_BUCKETS_S),
            llm_requests=await metrics.llm_requests(),
            commit_failures=await metrics.commit_failures(),
            push_results=await metrics.push_results(),
            queue_depth=queued,
            running=running,
        )
