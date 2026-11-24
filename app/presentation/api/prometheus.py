"""Prometheus text exposition format (0.0.4) for ``MetricsSnapshot``."""

from collections.abc import Iterable, Mapping

from app.application.metrics import DURATION_BUCKETS_S, MetricsSnapshot

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def render(snapshot: MetricsSnapshot) -> str:
    lines: list[str] = []

    _family(
        lines,
        "readme_generation_total",
        "counter",
        "Generations by final or current status and trigger.",
        (({"status": g.status, "trigger": g.trigger}, g.count) for g in snapshot.generations),
    )
    _histogram(lines, snapshot)
    _family(
        lines,
        "readme_llm_requests_total",
        "counter",
        "Generations that reached the LLM step, by provider, model and result (ok/error/invalid).",
        (
            ({"provider": r.provider, "model": r.model, "result": r.result}, r.count)
            for r in snapshot.llm_requests
        ),
    )
    _family(
        lines,
        "readme_commit_failures_total",
        "counter",
        "Failed commits back to the repository, by reason.",
        (({"reason": f.reason}, f.count) for f in snapshot.commit_failures),
    )
    _family(
        lines,
        "readme_push_events_total",
        "counter",
        "Push targets by outcome: queued/done/failed or the skip reason.",
        (({"result": p.result}, p.count) for p in snapshot.push_results),
    )
    _family(
        lines,
        "readme_queue_depth",
        "gauge",
        "Generations waiting for a worker.",
        [({}, snapshot.queue_depth)],
    )
    _family(
        lines,
        "readme_generations_running",
        "gauge",
        "Generations currently being produced.",
        [({}, snapshot.running)],
    )
    return "\n".join(lines) + "\n"


def _histogram(lines: list[str], snapshot: MetricsSnapshot) -> None:
    name = "readme_generation_duration_seconds"
    lines.append(f"# HELP {name} Duration of finished generation runs, by trigger.")
    lines.append(f"# TYPE {name} histogram")
    for histogram in snapshot.durations:
        trigger = {"trigger": histogram.trigger}
        for limit, cumulative in zip(DURATION_BUCKETS_S, histogram.buckets, strict=True):
            lines.append(f"{name}_bucket{_labels({**trigger, 'le': _number(limit)})} {cumulative}")
        lines.append(f"{name}_bucket{_labels({**trigger, 'le': '+Inf'})} {histogram.count}")
        lines.append(f"{name}_sum{_labels(trigger)} {_number(histogram.sum_seconds)}")
        lines.append(f"{name}_count{_labels(trigger)} {histogram.count}")


def _family(
    lines: list[str],
    name: str,
    kind: str,
    help_text: str,
    samples: Iterable[tuple[Mapping[str, str], int]],
) -> None:
    lines.append(f"# HELP {name} {help_text}")
    lines.append(f"# TYPE {name} {kind}")
    for labels, value in samples:
        lines.append(f"{name}{_labels(labels)} {value}")


def _labels(labels: Mapping[str, str]) -> str:
    if not labels:
        return ""
    body = ",".join(f'{key}="{_escape(value)}"' for key, value in labels.items())
    return "{" + body + "}"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"
