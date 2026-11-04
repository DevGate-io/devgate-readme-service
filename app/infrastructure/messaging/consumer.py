"""RabbitMQ SCM push consumer."""

import asyncio
import logging

import aio_pika
from pydantic import ValidationError

from app.application.dto.scm import ScmPushMessage
from app.config import get_settings
from app.container import get_container

logger = logging.getLogger(__name__)


async def run_listener() -> None:
    settings = get_settings()
    connection = await aio_pika.connect_robust(settings.amqp_url)
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=1)
    exchange = await channel.declare_exchange(
        settings.scm_exchange, aio_pika.ExchangeType.DIRECT, durable=True
    )
    queue = await channel.declare_queue(settings.scm_queue, durable=True)
    await queue.bind(exchange, routing_key=settings.scm_routing_key)

    push_service = get_container().push_service
    logger.info("Listening on %s / %s", settings.scm_exchange, settings.scm_routing_key)

    async with queue.iterator() as iterator:
        async for message in iterator:
            try:
                payload = ScmPushMessage.model_validate_json(message.body)
                await push_service.process(payload)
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


async def listener_main() -> None:
    while True:
        try:
            await run_listener()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("SCM listener crashed, reconnecting in 5s")
            await asyncio.sleep(5)
