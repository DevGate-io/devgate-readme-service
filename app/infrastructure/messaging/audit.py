"""RabbitMQ audit publisher (audit-service contract)."""

import json
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import aio_pika

from app.application.ports import AuditEvent
from app.domain.constants import SYSTEM_ACTOR

logger = logging.getLogger(__name__)


class RabbitAuditPublisher:
    """Implements ``AuditPublisher``. Best-effort: failures are logged, never raised."""

    EXCHANGE = "audit.exchange"
    ROUTING_KEY = "audit.routingKey"
    NOTIFICATION_ROUTING_KEY = "readme.notification"

    def __init__(self, amqp_url: str) -> None:
        self._amqp_url = amqp_url

    async def publish(self, event: AuditEvent) -> None:
        try:
            connection = await aio_pika.connect_robust(self._amqp_url)
            async with connection:
                channel = await connection.channel(on_return_raises=True)
                exchange = await channel.declare_exchange(
                    self.EXCHANGE, aio_pika.ExchangeType.DIRECT, durable=True
                )
                await exchange.publish(
                    aio_pika.Message(
                        body=json.dumps(self.serialize(event), ensure_ascii=False).encode("utf-8"),
                        content_type="application/json",
                        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    ),
                    routing_key=(
                        self.NOTIFICATION_ROUTING_KEY
                        if event.notification_id is not None
                        else self.ROUTING_KEY
                    ),
                )
        except Exception:
            logger.exception("Failed to publish audit event %s", event.action)

    @staticmethod
    def serialize(event: AuditEvent) -> dict[str, Any]:
        """``actorId`` must be a UUID and ``createdAt`` a ``LocalDateTime`` without offset."""
        message = {
            "action": event.action,
            "actorId": RabbitAuditPublisher._actor_uuid(event.actor_id),
            "target": {
                "type": event.target_type,
                "id": str(event.target_id),
                "label": event.target_label,
            },
            "payload": json.dumps(dict(event.payload), ensure_ascii=False),
            "createdAt": datetime.now(UTC).replace(tzinfo=None).isoformat(timespec="milliseconds"),
        }
        if event.notification_id is not None:
            message["notificationId"] = str(event.notification_id)
        return message

    @staticmethod
    def _actor_uuid(value: str) -> str:
        try:
            return str(UUID(value))
        except (ValueError, TypeError):
            return SYSTEM_ACTOR
