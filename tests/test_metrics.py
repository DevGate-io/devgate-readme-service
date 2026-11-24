import re
import uuid

import pytest

from app.application.metrics import (
    DURATION_BUCKETS_S,
    CommitFailureCount,
    DurationHistogram,
    GenerationCount,
    LlmRequestCount,
    MetricsSnapshot,
    PushResultCount,
)
from app.domain.models import (
    GenerationCommit,
    GenerationExecution,
    GenerationLlmSnapshot,
    GenerationReview,
    PushEventTarget,
    ReadmeGeneration,
)
from app.presentation.api import prometheus

# one sample line of the text exposition format
SAMPLE = re.compile(
    r'^[a-zA-Z_:][a-zA-Z0-9_:]*(\{([a-zA-Z_][a-zA-Z0-9_]*="([^"\\]|\\.)*",?)*\})? -?\d+(\.\d+)?$'
)


def _generation(
    status: str,
    trigger: str,
    *,
    duration_ms: int | None = None,
    reason: str | None = None,
    llm: tuple[str, str, str | None] | None = None,
    commit: str = "none",
) -> ReadmeGeneration:
    return ReadmeGeneration(
        service_id=uuid.uuid4(),
        branch="main",
        version=1,
        execution=GenerationExecution(
            status=status, trigger=trigger, duration_ms=duration_ms, skip_reason=reason
        ),
        review=GenerationReview(),
        commit=GenerationCommit(status=commit),
        llm=(
            GenerationLlmSnapshot(kind=llm[0], model=llm[1], prompt_hash=llm[2]) if llm else None
        ),
        created_by="admin",
    )


def _target(status: str, reason: str | None = None) -> PushEventTarget:
    return PushEventTarget(
        push_event_id=uuid.uuid4(),
        service_id=uuid.uuid4(),
        settings_id=uuid.uuid4(),
        status=status,
        reason=reason,
    )


@pytest.fixture
async def populated(session_factory):
    ollama, openai = ("ollama", "qwen", "h"), ("openai", "gpt", "h")
    rows = [
        _generation("succeeded", "push", duration_ms=800, llm=ollama),
        _generation("succeeded", "manual", duration_ms=20_000, llm=openai),
        _generation("failed", "push", duration_ms=2_000, reason="llm_failed", llm=ollama),
        _generation("failed", "push", duration_ms=40_000, reason="validation_failed", llm=ollama),
        _generation(
            "failed",
            "manual",
            duration_ms=3_000,
            reason="content_conflict",
            llm=ollama,
            commit="failed",
        ),
        _generation("queued", "push"),
        _generation("running", "manual", llm=("ollama", "qwen", None)),
        _generation("skipped", "push", duration_ms=100, reason="no_changes"),
        _target("queued"),
        _target("done"),
        _target("done"),
        _target("failed", "task_publish_failed"),
        _target("skipped", "bot_commit"),
        _target("skipped", "bot_commit"),
        _target("skipped", "cooldown"),
    ]
    async with session_factory() as session:
        session.add_all(rows)
        await session.commit()


async def _metrics(container):
    async with container.uow_factory() as uow:
        return uow.metrics


@pytest.mark.asyncio
async def test_generation_counts_by_status_and_trigger(container, populated) -> None:
    metrics = await _metrics(container)

    counts = {(g.status, g.trigger): g.count for g in await metrics.generation_counts()}

    assert counts == {
        ("succeeded", "push"): 1,
        ("succeeded", "manual"): 1,
        ("failed", "push"): 2,
        ("failed", "manual"): 1,
        ("queued", "push"): 1,
        ("running", "manual"): 1,
        ("skipped", "push"): 1,
    }


@pytest.mark.asyncio
async def test_duration_histograms_are_cumulative_per_trigger(container, populated) -> None:
    metrics = await _metrics(container)

    histograms = {h.trigger: h for h in await metrics.generation_durations(DURATION_BUCKETS_S)}

    # buckets: 1s 5s 15s 30s 60s 120s 300s 600s; queued/running rows have no duration yet
    assert histograms["push"].count == 4
    assert histograms["push"].sum_seconds == pytest.approx(42.9)
    assert list(histograms["push"].buckets) == [2, 3, 3, 3, 4, 4, 4, 4]
    assert histograms["manual"].count == 2
    assert histograms["manual"].sum_seconds == pytest.approx(23.0)
    assert list(histograms["manual"].buckets) == [0, 1, 1, 2, 2, 2, 2, 2]


@pytest.mark.asyncio
async def test_llm_requests_only_count_runs_that_reached_the_model(container, populated) -> None:
    metrics = await _metrics(container)

    requests = {(r.provider, r.model, r.result): r.count for r in await metrics.llm_requests()}

    assert requests == {
        ("ollama", "qwen", "ok"): 2,  # incl. the one whose commit failed afterwards
        ("ollama", "qwen", "error"): 1,
        ("ollama", "qwen", "invalid"): 1,
        ("openai", "gpt", "ok"): 1,
    }


@pytest.mark.asyncio
async def test_commit_failures_by_reason(container, populated) -> None:
    metrics = await _metrics(container)

    failures = {f.reason: f.count for f in await metrics.commit_failures()}

    assert failures == {"content_conflict": 1}


@pytest.mark.asyncio
async def test_push_results_use_the_skip_reason_or_the_status(container, populated) -> None:
    metrics = await _metrics(container)

    results = {r.result: r.count for r in await metrics.push_results()}

    assert results == {"queued": 1, "done": 2, "failed": 1, "bot_commit": 2, "cooldown": 1}


@pytest.mark.asyncio
async def test_queue_depth(container, populated) -> None:
    metrics = await _metrics(container)

    assert await metrics.queue_depth() == (1, 1)


@pytest.mark.asyncio
async def test_empty_database_gives_an_empty_snapshot(container) -> None:
    async with container.uow_factory() as uow:
        snapshot = await container.metrics_service.snapshot(uow)

    assert snapshot == MetricsSnapshot(
        generations=[], durations=[], llm_requests=[], commit_failures=[], push_results=[]
    )


# ---- endpoint -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_metrics_endpoint_is_public_prometheus_text(anonymous_client, populated) -> None:
    response = await anonymous_client.get("/readme/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/plain; version=0.0.4; charset=utf-8"
    body = response.text
    for name in (
        "readme_generation_total",
        "readme_generation_duration_seconds",
        "readme_llm_requests_total",
        "readme_commit_failures_total",
        "readme_push_events_total",
        "readme_queue_depth",
    ):
        assert f"# TYPE {name} " in body
    assert 'readme_generation_total{status="failed",trigger="push"} 2' in body
    assert 'readme_llm_requests_total{provider="ollama",model="qwen",result="error"} 1' in body
    assert 'readme_commit_failures_total{reason="content_conflict"} 1' in body
    assert 'readme_push_events_total{result="bot_commit"} 2' in body
    assert "readme_queue_depth 1" in body
    assert 'readme_generation_duration_seconds_bucket{trigger="push",le="+Inf"} 4' in body


@pytest.mark.asyncio
async def test_metrics_endpoint_on_an_empty_database(anonymous_client) -> None:
    response = await anonymous_client.get("/readme/metrics")

    assert response.status_code == 200
    assert "readme_queue_depth 0" in response.text
    assert "readme_generations_running 0" in response.text


@pytest.mark.asyncio
async def test_every_sample_line_is_valid_exposition_format(anonymous_client, populated) -> None:
    body = (await anonymous_client.get("/readme/metrics")).text

    assert body.endswith("\n")
    for line in body.splitlines():
        if line.startswith("#"):
            assert re.match(r"^# (HELP|TYPE) [a-zA-Z_:][a-zA-Z0-9_:]* .+$", line), line
        else:
            assert SAMPLE.match(line), line


# ---- renderer -------------------------------------------------------------------------


def test_histogram_rendering_is_cumulative_with_inf_sum_and_count() -> None:
    snapshot = MetricsSnapshot(
        durations=[
            DurationHistogram(
                trigger="push",
                count=5,
                sum_seconds=12.5,
                buckets=[1, 2, 3, 4, 4, 5, 5, 5],
            )
        ]
    )

    text = prometheus.render(snapshot)

    assert 'readme_generation_duration_seconds_bucket{trigger="push",le="1"} 1' in text
    assert 'readme_generation_duration_seconds_bucket{trigger="push",le="600"} 5' in text
    assert 'readme_generation_duration_seconds_bucket{trigger="push",le="+Inf"} 5' in text
    assert 'readme_generation_duration_seconds_sum{trigger="push"} 12.5' in text
    assert 'readme_generation_duration_seconds_count{trigger="push"} 5' in text


def test_label_values_are_escaped() -> None:
    snapshot = MetricsSnapshot(
        generations=[GenerationCount('we"ird\\', "line\nbreak", 3)],
        llm_requests=[LlmRequestCount("p", 'm"1', "ok", 1)],
        commit_failures=[CommitFailureCount("a\\b", 1)],
        push_results=[PushResultCount("x", 2)],
    )

    text = prometheus.render(snapshot)

    assert r'readme_generation_total{status="we\"ird\\",trigger="line\nbreak"} 3' in text
    assert r'model="m\"1"' in text
    assert r'reason="a\\b"' in text
    for line in text.splitlines():
        assert "\n" not in line


def test_families_without_samples_still_declare_their_type() -> None:
    text = prometheus.render(MetricsSnapshot())

    assert "# TYPE readme_generation_total counter" in text
    assert "# TYPE readme_generation_duration_seconds histogram" in text
    assert "# TYPE readme_queue_depth gauge" in text
