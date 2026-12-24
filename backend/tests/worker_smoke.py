"""Run explicitly with manage.py test tests.worker_smoke --keepdb --noinput."""
from datetime import timedelta
from time import monotonic, sleep

from celery.beat import Scheduler
from celery.contrib.testing.worker import start_worker
from django.test import TransactionTestCase
from django.utils import timezone

from config.celery import app
from config.local import check_local_storage
from django.db import connection
from events.models import Notification, OutboxEvent
from events.outbox import claim
from events.tasks import deliver
from .test_tasks import Scenario


class WorkerSmoke(Scenario, TransactionTestCase):
    def test_real_memurai_delivery_after_lost_job(self):
        check_local_storage(connection.settings_dict, app.conf.broker_url, "nexus_test", 3)
        self.assertFalse(app.conf.task_always_eager)
        self.assertTrue(app.conf.broker_transport_options["global_keyprefix"].startswith("test-"))
        stale = claim()
        # Publish then explicitly consume and discard this isolated test job before execution.
        deliver.apply_async(args=stale, queue="lost")
        with app.connection_for_read() as broker:
            with broker.SimpleQueue("lost") as queue:
                dropped = queue.get(timeout=5)
                dropped.ack()
        OutboxEvent.objects.filter(pk=stale[0]).update(lease_expires_at=timezone.now() - timedelta(seconds=1))
        with start_worker(app, pool="solo", perform_ping_check=False, shutdown_timeout=15):
            # Exercise the actual Beat schedule without waiting for a wall-clock interval.
            beat = Scheduler(app=app)
            beat.schedule["dispatch"].last_run_at = app.now() - timedelta(seconds=12)
            beat.tick()
            beat.close()
            until = monotonic() + 20
            while monotonic() < until and OutboxEvent.objects.exclude(status="DONE").exists():
                sleep(0.15)
            self.assertEqual(OutboxEvent.objects.filter(status="DONE").count(), 3)
            self.assertEqual(OutboxEvent.objects.get(pk=stale[0]).attempts, 2)
            self.assertEqual(Notification.objects.count(), 3)
