from celery import Celery

from app.config import get_settings

cfg = get_settings()

celery_app = Celery("devgate_readme", broker=cfg.amqp_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_backend=None,
    task_default_queue="readme",
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_time_limit=cfg.readme_task_time_limit_s,
    task_soft_time_limit=cfg.readme_task_soft_time_limit_s,
)
