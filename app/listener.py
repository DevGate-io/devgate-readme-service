"""SCM push listener entrypoint: ``python -m app.listener``.

The consumer lives in the infrastructure layer and is wired by the container;
this module only keeps the historical module path used by Docker and Makefile.
"""

import asyncio

from app.container import get_container


async def listener_main() -> None:
    await get_container().scm_consumer.run_forever()


__all__ = ["listener_main"]


if __name__ == "__main__":
    asyncio.run(listener_main())
