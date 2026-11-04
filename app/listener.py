"""SCM push listener entrypoint: ``python -m app.listener``.

The consumer itself lives in the infrastructure layer; this module only keeps
the historical module path used by Docker and Makefile working.
"""

import asyncio

from app.infrastructure.messaging.consumer import listener_main

__all__ = ["listener_main"]


if __name__ == "__main__":
    asyncio.run(listener_main())
