"""One free web process. PostgreSQL keeps unfinished work across cold starts."""
import asyncio
import logging
from time import monotonic

from config.asgi import application as nexus
from channels.db import database_sync_to_async
from events import outbox, reminders

logger = logging.getLogger(__name__)


async def drain(stop):
    next_scan = 0
    while not stop.is_set():
        try:
            await database_sync_to_async(outbox.dispatch_batch, thread_sensitive=False)(outbox.consume, limit=20)
            if monotonic() >= next_scan:
                await database_sync_to_async(reminders.scan, thread_sensitive=False)()
                next_scan = monotonic() + 900
        except Exception:
            logger.exception("Background processing interrupted")
        try:
            await asyncio.wait_for(stop.wait(), timeout=10)
        except TimeoutError:
            pass


async def application(scope, receive, send):
    if scope["type"] != "lifespan":
        return await nexus(scope, receive, send)
    await receive()
    stop = asyncio.Event()
    worker = asyncio.create_task(drain(stop))
    await send({"type": "lifespan.startup.complete"})
    await receive()
    stop.set()
    await worker
    await send({"type": "lifespan.shutdown.complete"})
