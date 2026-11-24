"""Broker reachability check for ``/readme/ready``."""

import asyncio

import aio_pika


class BrokerProbe:
    def __init__(self, amqp_url: str, *, timeout_s: float = 3) -> None:
        self._amqp_url = amqp_url
        self._timeout_s = timeout_s

    async def ping(self) -> None:
        async with asyncio.timeout(self._timeout_s):
            connection = await aio_pika.connect_robust(self._amqp_url)
            await connection.close()
