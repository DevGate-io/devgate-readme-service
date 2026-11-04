import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import aio_pika

from app.config import get_settings

logger = logging.getLogger(__name__)

AUDIT_EXCHANGE = "audit.exchange"
AUDIT_ROUTING_KEY = "audit.routingKey"
SYSTEM_ACTOR_ID = "00000000-0000-0000-0000-000000000000"


def _valid_uuid(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, TypeError):
        return SYSTEM_ACTOR_ID


async def publish_audit(
    action: str,
    actor_id: str,
    target_type: str,
    target_id: UUID | str,
    target_label: str,
    payload: dict[str, Any] | None = None,
) -> None:
    """Publish an audit event. Audit delivery is best-effort and never fails the request."""
    body = {
        "action": action,
        "actorId": _valid_uuid(actor_id),
        "target": {
            "type": target_type,
            "id": str(target_id),
            "label": target_label,
        },
        "payload": json.dumps(payload or {}, ensure_ascii=False),
        # audit-service deserializes createdAt as LocalDateTime: no offset.
        "createdAt": datetime.now(UTC).replace(tzinfo=None).isoformat(timespec="milliseconds"),
    }

    try:
        connection = await aio_pika.connect_robust(get_settings().amqp_url)
        async with connection:
            channel = await connection.channel()
            exchange = await channel.declare_exchange(
                AUDIT_EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True
            )
            await exchange.publish(
                aio_pika.Message(
                    body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                    content_type="application/json",
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                ),
                routing_key=AUDIT_ROUTING_KEY,
            )
    except Exception:
        logger.exception("Failed to publish audit event %s", action)


class RabbitAuditPublisher:
    """Adapter implementing the application ``AuditPublisher`` port."""

    async def publish(
        self,
        action: str,
        actor_id: str,
        target_type: str,
        target_id: UUID | str,
        target_label: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        await publish_audit(action, actor_id, target_type, target_id, target_label, payload)
