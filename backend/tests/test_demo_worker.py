"""Run the hosted demo worker against isolated PostgreSQL and Memurai."""
import asyncio
from unittest.mock import patch

from django.test import TransactionTestCase

from config.demo_asgi import application
from events.models import Notification, OutboxEvent
from .test_tasks import Scenario


class DemoWorker(Scenario, TransactionTestCase):
    def test_lifespan_delivery(self):
        async def exercise():
            started = asyncio.Event()
            sent = []

            async def send(message):
                sent.append(message["type"])

            async def receive():
                if not sent:
                    return {"type": "lifespan.startup"}
                await asyncio.wait_for(started.wait(), timeout=20)
                return {"type": "lifespan.shutdown"}

            async def mark_scan():
                started.set()

            from config import demo_asgi
            wrap = demo_asgi.database_sync_to_async

            def observe(fn, **kwargs):
                if fn is demo_asgi.reminders.scan:
                    return mark_scan
                return wrap(fn, **kwargs)

            with patch.object(demo_asgi, "database_sync_to_async", observe):
                await application({"type": "lifespan"}, receive, send)
            self.assertEqual(sent, ["lifespan.startup.complete", "lifespan.shutdown.complete"])

        asyncio.run(exercise())
        self.assertFalse(OutboxEvent.objects.exclude(status="DONE").exists())
        self.assertTrue(Notification.objects.exists())
