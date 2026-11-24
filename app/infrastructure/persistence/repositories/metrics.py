"""Aggregate queries behind ``/readme/metrics``."""

from collections.abc import Sequence

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.metrics import (
    CommitFailureCount,
    DurationHistogram,
    GenerationCount,
    LlmRequestCount,
    PushResultCount,
)
from app.domain.models import (
    GenerationCommit,
    GenerationExecution,
    GenerationLlmSnapshot,
    PushEventTarget,
)

_UNKNOWN = "unknown"


class SqlAlchemyMetricsRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def generation_counts(self) -> list[GenerationCount]:
        rows = await self._session.execute(
            select(GenerationExecution.status, GenerationExecution.trigger, func.count())
            .group_by(GenerationExecution.status, GenerationExecution.trigger)
            .order_by(GenerationExecution.status, GenerationExecution.trigger)
        )
        return [GenerationCount(status, trigger, count) for status, trigger, count in rows]

    async def generation_durations(self, buckets: Sequence[float]) -> list[DurationHistogram]:
        duration = GenerationExecution.duration_ms
        within = [
            func.coalesce(func.sum(case((duration <= round(limit * 1000), 1), else_=0)), 0)
            for limit in buckets
        ]
        rows = await self._session.execute(
            select(
                GenerationExecution.trigger,
                func.count(),
                func.coalesce(func.sum(duration), 0),
                *within,
            )
            .where(duration.is_not(None))
            .group_by(GenerationExecution.trigger)
            .order_by(GenerationExecution.trigger)
        )
        return [
            DurationHistogram(
                trigger=trigger,
                count=count,
                sum_seconds=float(total_ms) / 1000,
                buckets=[int(value) for value in cumulative],
            )
            for trigger, count, total_ms, *cumulative in rows
        ]

    async def llm_requests(self) -> list[LlmRequestCount]:
        """Runs that reached the LLM step (the prompt hash is stored before the call)."""
        rows = await self._session.execute(
            select(
                GenerationLlmSnapshot.kind,
                GenerationLlmSnapshot.model,
                GenerationExecution.status,
                GenerationExecution.skip_reason,
                func.count(),
            )
            .join(
                GenerationExecution,
                GenerationExecution.generation_id == GenerationLlmSnapshot.generation_id,
            )
            .where(GenerationLlmSnapshot.prompt_hash.is_not(None))
            .group_by(
                GenerationLlmSnapshot.kind,
                GenerationLlmSnapshot.model,
                GenerationExecution.status,
                GenerationExecution.skip_reason,
            )
        )
        totals: dict[tuple[str, str, str], int] = {}
        for kind, model, status, reason, count in rows:
            key = (kind or _UNKNOWN, model or _UNKNOWN, self._llm_result(status, reason))
            totals[key] = totals.get(key, 0) + count
        return [
            LlmRequestCount(provider, model, result, count)
            for (provider, model, result), count in sorted(totals.items())
        ]

    async def commit_failures(self) -> list[CommitFailureCount]:
        rows = await self._session.execute(
            select(GenerationExecution.skip_reason, func.count())
            .join(
                GenerationCommit,
                GenerationCommit.generation_id == GenerationExecution.generation_id,
            )
            .where(GenerationCommit.status == "failed")
            .group_by(GenerationExecution.skip_reason)
            .order_by(GenerationExecution.skip_reason)
        )
        return [CommitFailureCount(reason or _UNKNOWN, count) for reason, count in rows]

    async def push_results(self) -> list[PushResultCount]:
        rows = await self._session.execute(
            select(PushEventTarget.status, PushEventTarget.reason, func.count()).group_by(
                PushEventTarget.status, PushEventTarget.reason
            )
        )
        totals: dict[str, int] = {}
        for status, reason, count in rows:
            # a skipped target is explained by its reason, anything else by its status
            result = reason if status == "skipped" and reason else status
            totals[result] = totals.get(result, 0) + count
        return [PushResultCount(result, count) for result, count in sorted(totals.items())]

    async def queue_depth(self) -> tuple[int, int]:
        rows = await self._session.execute(
            select(GenerationExecution.status, func.count())
            .where(GenerationExecution.status.in_(("queued", "running")))
            .group_by(GenerationExecution.status)
        )
        counts = {status: count for status, count in rows}
        return counts.get("queued", 0), counts.get("running", 0)

    @staticmethod
    def _llm_result(status: str, reason: str | None) -> str:
        if status == "failed" and reason == "llm_failed":
            return "error"
        if status == "failed" and reason == "validation_failed":
            return "invalid"
        return "ok"
