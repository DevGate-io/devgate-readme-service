"""SCM push listener entrypoint: ``python -m app.listener``.

The consumer lives in the infrastructure layer and is wired by the container;
this module only keeps the historical module path used by Docker and Makefile.
"""

import asyncio

from app.config import get_settings
from app.container import get_container
from app.infrastructure.observability import configure_logging


async def listener_main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    await get_container().scm_consumer.run_forever()


__all__ = ["listener_main"]


if __name__ == "__main__":
    asyncio.run(listener_main())
