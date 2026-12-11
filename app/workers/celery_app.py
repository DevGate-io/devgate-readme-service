from typing import Any

from celery import Celery
from celery.signals import setup_logging

from app.config import get_settings
from app.infrastructure.observability import configure_logging

cfg = get_settings()

celery_app = Celery("devgate_readme", broker=cfg.amqp_url, include=["app.workers.tasks"])
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_backend=None,
    task_default_queue="readme",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    # RabbitMQ 4.3+ denies transient non-exclusive queues (deprecated feature
    # `transient_nonexcl_queues`); celery's pidbox/reply and event (gossip) queues are exactly
    # that by default, so the worker consumer crash-loops on Queue.declare. Exclusive is allowed.
    control_queue_exclusive=True,
    event_queue_exclusive=True,
    task_time_limit=cfg.readme_task_time_limit_s,
    task_soft_time_limit=cfg.readme_task_soft_time_limit_s,
)


@setup_logging.connect  # type: ignore[untyped-decorator]
def _configure_worker_logging(**_: Any) -> None:
    """Connecting to this signal stops Celery from installing its own log handlers."""
    configure_logging(cfg.log_level, cfg.log_format)
