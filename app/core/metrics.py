"""Operational metrics read model (Prometheus ``/readme/metrics``).

The numbers come from the database, not from in-process counters: generations run in
the Celery worker and pushes in the listener, while the endpoint is served by the API
process, so only the shared store sees all of them. The totals are therefore
"rows per state", and they would drop if history is ever pruned (retention is Phase 2).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

# Generation runs are dominated by the LLM call: seconds to a few minutes.
DURATION_BUCKETS_S: tuple[float, ...] = (1, 5, 15, 30, 60, 120, 300, 600)


@dataclass(frozen=True, slots=True)
class GenerationCount:
    status: str
    trigger: str
    count: int


@dataclass(frozen=True, slots=True)
class DurationHistogram:
    """Cumulative bucket counts aligned with ``DURATION_BUCKETS_S``."""

    trigger: str
    count: int
    sum_seconds: float
    buckets: Sequence[int]


@dataclass(frozen=True, slots=True)
class LlmRequestCount:
    provider: str
    model: str
    result: str
    count: int


@dataclass(frozen=True, slots=True)
class CommitFailureCount:
    reason: str
    count: int


@dataclass(frozen=True, slots=True)
class PushResultCount:
    result: str
    count: int


@dataclass(frozen=True, slots=True)
class MetricsSnapshot:
    generations: Sequence[GenerationCount] = field(default_factory=tuple)
    durations: Sequence[DurationHistogram] = field(default_factory=tuple)
    llm_requests: Sequence[LlmRequestCount] = field(default_factory=tuple)
    commit_failures: Sequence[CommitFailureCount] = field(default_factory=tuple)
    push_results: Sequence[PushResultCount] = field(default_factory=tuple)
    queue_depth: int = 0
    running: int = 0
