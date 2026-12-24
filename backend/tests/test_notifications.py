from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from io import StringIO
from unittest.mock import Mock, patch

from django.core.management import call_command
from django.db import connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from events import outbox, reminders
from events.models import Notification, OutboxEvent
from tasks.dates import business_today
from tasks.models import Task
from workspaces.services import remove_member
from .test_tasks import Scenario
from .test_workspaces import client_for

ROOT = "/api/v1/notifications/"


def drain():
    outbox.dispatch_batch(outbox.consume)


class DeliveryTests(Scenario, TestCase):
    def test_duplicate_expired_and_stale_tokens(self):
        old = outbox.claim()
        row = OutboxEvent.objects.filter(pk=old[0])
        row.update(lease_expires_at=timezone.now() - timedelta(seconds=1))
        new = outbox.claim()
        self.assertEqual(new[0], old[0])
        self.assertNotEqual(new[1], old[1])
        outbox.consume(*old)
        outbox.fail(*old, "late")
        self.assertFalse(Notification.objects.exists())
        with patch.object(outbox.notification_created, "send_robust") as hint:
            with self.captureOnCommitCallbacks(execute=True):
                outbox.consume(*new)
                outbox.consume(*new)
                hint.assert_not_called()
            hint.assert_called_once()
        self.assertEqual(row.get().status, "DONE")
        self.assertEqual(Notification.objects.count(), 1)

    def test_consumer_rollback_and_publish_failure(self):
        with self.assertLogs("events.outbox"):
            self.assertEqual(outbox.dispatch_batch(Mock(side_effect=OSError("broker offline"))), 0)
        failed = OutboxEvent.objects.get(last_error_code="publish_failed")
        self.assertEqual(failed.status, "PENDING")
        self.assertGreater(failed.available_at, timezone.now())
        lease = outbox.claim()
        real_finish = outbox.finish

        def crash_before_completion(row, status, code=None):
            if status == "DONE":
                raise RuntimeError("Simulate interruption after inserting alerts")
            real_finish(row, status, code)

        with patch("events.outbox.finish", crash_before_completion), self.assertRaises(RuntimeError):
            outbox.consume(*lease)
        self.assertFalse(Notification.objects.exists())
        rolled_back = OutboxEvent.objects.get(pk=lease[0])
        self.assertIsNone(rolled_back.processed_at)
        self.assertEqual(rolled_back.status, "PENDING")
        self.assertEqual(rolled_back.last_error_code, "processing_failed")

    def test_retry_budget_and_operator_recovery(self):
        row = OutboxEvent.objects.order_by("created_at", "pk").first()
        row.attempts = outbox.MAX_ATTEMPTS - 1
        row.save()
        with self.assertLogs("events.outbox"):
            outbox.dispatch_batch(Mock(side_effect=OSError()))
        self.assertEqual(OutboxEvent.objects.get(pk=row.pk).status, "DEAD")
        call_command("outbox_status", "--retry", str(row.pk), stdout=StringIO())
        drain()
        self.assertEqual(OutboxEvent.objects.get(pk=row.pk).status, "DONE")

    def test_current_roles_and_final_attempt(self):
        self.start()
        attempt = self.submit()
        self.reviewer.post(self.url + "reject/", {"submission_id": attempt, "feedback": "Revise"}, format="json")
        second = self.submit()
        drain()
        reviews = Notification.objects.filter(notification_type="TASK_SUBMITTED")
        self.assertEqual(reviews.count(), 2)
        self.assertTrue(all(n.event.payload["submission_id"] == second for n in reviews))
        decision = Notification.objects.get(notification_type="TASK_REJECTED")
        self.assertEqual(decision.event.payload["submission_id"], attempt)
        self.assertEqual(decision.recipient_id, self.cara.pk)

    def test_stale_assignment_and_actor_suppression(self):
        self.admin.patch(self.url, {"assigned_to": self.alice.pk}, format="json")
        drain()
        self.assertFalse(Notification.objects.filter(task__isnull=False).exists())

    def test_preferences_and_deleted_comment(self):
        path = ROOT + "preferences/"
        prefs = self.worker.get(path).json()
        self.assertEqual(prefs, dict(MENTIONS=True, DEADLINE_REMINDERS=True, OVERDUE_REMINDERS=True))
        self.assertEqual(self.worker.put(path, {"MENTIONS": 1}, format="json").status_code, 400)
        prefs["MENTIONS"] = False
        self.worker.put(path, prefs, format="json")
        for enabled in (False, True):
            prefs["MENTIONS"] = enabled
            self.worker.put(path, prefs, format="json")
            comment = self.admin.post(self.url + "comments/", {"body": "private text",
                                      "mentioned_user_ids": [self.cara.pk]}, format="json").json()
            drain()
            data = self.worker.get(ROOT, {"type": "COMMENT_MENTIONED"}).json()
            self.assertEqual(len(data["results"]), int(enabled))
            self.assertNotIn("private text", str(data))
        self.admin.delete(self.url + f'comments/{comment["id"]}/')
        self.assertEqual(self.worker.get(ROOT, {"type": "COMMENT_MENTIONED"}).json()["results"], [])

    def test_feed_cursor_count_read_and_revocation(self):
        drain()
        first = self.worker.get(ROOT, {"page_size": 1, "unread": "true"}).json()
        self.assertTrue(first["has_more"])
        second = self.worker.get(ROOT, {"cursor": first["next_cursor"]}).json()["results"][0]
        self.assertNotEqual(first["results"][0]["id"], second["id"])
        url = ROOT + str(second["id"]) + "/read/"
        self.assertEqual(client_for(self.dan).post(url).status_code, 404)
        stamp = self.worker.post(url).json()["read_at"]
        self.assertIsNotNone(stamp)
        self.assertEqual(self.worker.post(url).json()["read_at"], stamp)
        self.assertEqual(self.worker.get(ROOT + "unread-count/").json()["unread_count"], 1)
        self.assertEqual(self.worker.get(ROOT, {"cursor": "broken"}).status_code, 400)
        self.assertEqual(self.worker.get(ROOT, {"unread": "maybe"}).status_code, 400)
        self.assertEqual(self.worker.get(ROOT, {"type": "INVALID"}).status_code, 400)
        self.admin.patch(self.url, {"assigned_to": self.bob.pk}, format="json")
        self.assertEqual(self.worker.get(ROOT + "unread-count/").json()["unread_count"], 0)
        remove_member(self.alice, self.ws.pk, self.member.pk)
        self.assertEqual(self.worker.get(ROOT).json()["results"], [])
        self.assertEqual(self.worker.post(url).status_code, 404)

    def test_bounded_read_all_and_workspace_scope(self):
        drain()
        cutoff = Notification.objects.filter(recipient=self.cara).latest("pk").pk
        self.create(title="Newer")
        drain()
        path = ROOT + "read-all/"
        body = {"workspace_id": self.ws.pk, "through_id": cutoff}
        self.assertEqual(self.worker.post(path, body, format="json").json(), {"updated": 2, "unread_count": 1})
        self.assertEqual(self.worker.post(path, body, format="json").json()["updated"], 0)
        self.assertEqual(self.reviewer.get(ROOT + "unread-count/").json()["unread_count"], 1)
        self.admin.delete(self.url)
        self.assertEqual(self.worker.get(ROOT, {"type": "TASK_ASSIGNED"}).json()["results"][0]["body"], "Newer")

    def test_reminder_windows_dedup_and_stale_deadline(self):
        today = business_today()
        Task.objects.update(deadline=today + timedelta(days=1))
        for offset, expected in ((0, 1), (1, 1), (2, 3), (9, 0)):
            day = today + timedelta(days=offset)
            with patch("events.reminders.business_today", return_value=day), patch(
                    "events.delivery.business_today", return_value=day):
                self.assertEqual(reminders.scan(), expected)
                self.assertEqual(reminders.scan(), 0)
                drain()
        self.assertEqual(Notification.objects.filter(notification_type="TASK_OVERDUE").count(), 3)
        Task.objects.update(deadline=today)
        self.assertEqual(reminders.scan(), 1)
        Task.objects.update(deadline=today + timedelta(days=3))
        drain()
        self.assertEqual(Notification.objects.filter(notification_type="DEADLINE_APPROACHING").count(), 2)

    def test_unlock_and_approved_deadline(self):
        self.create(title="Downstream", prerequisite_ids=[Task.objects.get().pk])
        self.start()
        attempt = self.submit()
        reminders.scan()
        response = self.admin.post(self.url + "approve/", {"submission_id": attempt}, format="json")
        self.assertEqual(response.status_code, 200)
        drain()
        alert = Notification.objects.get(notification_type="TASK_UNBLOCKED")
        self.assertEqual(alert.recipient_id, self.cara.pk)
        self.assertEqual(alert.task.title, "Downstream")
        self.assertFalse(Notification.objects.filter(notification_type="TASK_OVERDUE", task__status="APPROVED").exists())


class ReminderRace(Scenario, TransactionTestCase):
    def test_overlapping_scans(self):
        barrier = Barrier(2)

        def run():
            try:
                barrier.wait(timeout=5)
                return reminders.scan()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(run) for _ in range(2)]
            self.assertCountEqual([job.result(timeout=15) for job in jobs], [0, 3])
        self.assertEqual(OutboxEvent.objects.filter(event_type="TASK_OVERDUE").count(), 3)
