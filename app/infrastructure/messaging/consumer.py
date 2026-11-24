"""RabbitMQ consumer of SCM push events (``scm.events`` / ``scm.push``)."""

import asyncio
import logging
from dataclasses import dataclass

import aio_pika
from pydantic import ValidationError

from app.application.dto.scm import ScmPushMessage
from app.application.services.push import PushService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ScmQueueBinding:
    amqp_url: str
    exchange: str
    routing_key: str
    queue: str


class ScmPushConsumer:
    """Malformed message → reject; first failure → requeue; second (redelivered) → reject."""

    RECONNECT_DELAY_S = 5

    def __init__(self, push_service: PushService, binding: ScmQueueBinding) -> None:
        self._push_service = push_service
        self._binding = binding

    async def run_forever(self) -> None:
        while True:
            try:
                await self.consume()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "SCM listener crashed, reconnecting in %ss", self.RECONNECT_DELAY_S
                )
                await asyncio.sleep(self.RECONNECT_DELAY_S)

    async def consume(self) -> None:
        binding = self._binding
        connection = await aio_pika.connect_robust(binding.amqp_url)
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=1)
        exchange = await channel.declare_exchange(
            binding.exchange, aio_pika.ExchangeType.DIRECT, durable=True
        )
        queue = await channel.declare_queue(binding.queue, durable=True)
        await queue.bind(exchange, routing_key=binding.routing_key)
        logger.info("Listening on %s / %s", binding.exchange, binding.routing_key)

        async with queue.iterator() as iterator:
            async for message in iterator:
                await self._handle(message)

    async def _handle(self, message: aio_pika.abc.AbstractIncomingMessage) -> None:
        try:
            payload = ScmPushMessage.model_validate_json(message.body)
            await self._push_service.process(payload)
        except (ValidationError, ValueError):
            logger.exception("Malformed SCM push message, rejecting")
            await message.reject(requeue=False)
        except Exception:
            if message.redelivered:
                logger.exception("SCM push failed twice, rejecting")
                await message.reject(requeue=False)
            else:
                logger.exception("Failed to process SCM push, requeueing")
                await message.nack(requeue=True)
        else:
            await message.ack()
