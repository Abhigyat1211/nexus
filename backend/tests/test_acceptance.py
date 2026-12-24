from datetime import datetime, timezone
from io import StringIO
import json
from secrets import token_urlsafe
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.db import connection
from django.test import TestCase

from accounts.models import User
from activity.models import ActivityLog
from config.local import check_local_storage
from tasks.models import Submission, Task
from workspaces.models import Workspace
from .test_tasks import Scenario
from .test_workspaces import ROOT, client_for


class AcceptanceTests(Scenario, TestCase):
    def test_attempt_audit_trail_and_current_assignment(self):
        self.start()
        first = self.submit()
        result = self.reviewer.post(self.url + "reject/", {"submission_id": first, "feedback": "Redo"},
                                    format="json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.admin.patch(self.url, {"assigned_to": self.alice.pk}, format="json").status_code, 200)
        self.assertEqual(self.worker.get(self.root + "activity/").json()["count"], 0)
        second = self.submit(client=self.admin)
        result = self.reviewer.post(self.url + "approve/", {"submission_id": second}, format="json")
        self.assertEqual(result.status_code, 200)

        events = list(ActivityLog.objects.filter(task=Task.objects.get()).order_by("id"))
        expected = [
            ("TASK_CREATED", "alice"), ("TASK_ASSIGNED", "alice"), ("TASK_STARTED", "cara"),
            ("TASK_SUBMITTED", "cara"), ("TASK_REJECTED", "bob"), ("TASK_ASSIGNED", "alice"),
            ("TASK_SUBMITTED", "alice"), ("TASK_APPROVED", "bob"),
        ]
        self.assertEqual([(e.action, e.actor.username) for e in events], expected)
        self.assertTrue(all(e.details["task_title"] == "Schema" for e in events))
        for number, pk, sent, decided in [(1, first, events[3], events[4]), (2, second, events[6], events[7])]:
            attempt = Submission.objects.get(pk=pk)
            for event in (sent, decided):
                self.assertEqual((event.details["submission_id"], event.details["attempt_number"]), (pk, number))
            self.assertLessEqual(attempt.submitted_at, sent.created_at)
            self.assertLessEqual(sent.created_at, attempt.reviewed_at)
            self.assertLessEqual(attempt.reviewed_at, decided.created_at)

    def test_non_assignee_and_outsider_writes(self):
        self.start()
        for client, expected in [(self.reviewer, 403), (client_for(self.dan), 404)]:
            self.assertEqual(client.patch(self.url, {"progress_notes": "Forged"}, format="json").status_code, expected)
            self.assertEqual(client.post(self.url + "submit/", {"notes": "Forged"}, format="json").status_code, expected)
        self.assertFalse(Submission.objects.exists())
        self.assertEqual(Task.objects.get().progress_notes, "")

    def test_kolkata_midnight_changes_filter_and_dashboard(self):
        # 18:30 UTC is midnight in Asia/Kolkata. Keep the same task and cache.
        with patch("django.utils.timezone.now") as clock:
            for instant, count in [(datetime(2020, 5, 1, 18, 29, 59, tzinfo=timezone.utc), 0),
                                   (datetime(2020, 5, 1, 18, 30, tzinfo=timezone.utc), 1)]:
                clock.return_value = instant
                page = self.worker.get(self.tasks + "?overdue=true").json()
                self.assertEqual(page["count"], count)
                self.assertEqual(self.worker.get(self.url).json()["is_overdue"], bool(count))
                self.assertEqual(self.worker.get(self.root + "dashboard/").json()["summary"]["overdue"], count)


class DemoAndContractTests(TestCase):
    def test_local_guard(self):
        db = connection.settings_dict
        self.assertEqual(db["NAME"], "nexus_test")
        for alias in ("default", "dashboard"):
            check_local_storage(db, settings.CACHES[alias]["LOCATION"], "nexus_test", 1)
        for host, url in [("db.example.invalid", "redis://localhost:6379/1"),
                          ("localhost", "redis://127.0.0.1:6379/0"),
                          ("localhost", "redis://localhost:6379/1?db=0")]:
            with self.assertRaises(ImproperlyConfigured):
                check_local_storage({**db, "HOST": host}, url, "nexus_test", 1)

    @patch("workspaces.management.commands.seed_demo.getpass", return_value=token_urlsafe(32))
    def test_mentor_seed_repeatable_and_scoped(self, prompt):
        for _ in range(2):
            call_command("seed_demo", stdout=StringIO())
        prompt.assert_called_once()
        self.assertEqual(User.objects.count(), 4)
        self.assertEqual(Workspace.objects.count(), 2)
        self.assertEqual(Task.objects.count(), 5)
        engineering = Workspace.objects.get(name="Mentor Engineering")
        path = f"{ROOT}{engineering.pk}/"
        alice = client_for(User.objects.get(username="mentor_alice"))
        roles = {row["name"]: row["my_role"] for row in alice.get(ROOT).json()["results"]}
        self.assertEqual(roles, {"Mentor Engineering": "ADMIN", "Mentor Research": "MEMBER"})
        metrics = alice.get(path + "dashboard/").json()["summary"]
        self.assertEqual(metrics, dict(total=4, pending=3, completed=1, overdue=1, blocked=0,
                                       awaiting_approval=1, completion_rate=25.0))
        dana = client_for(User.objects.get(username="mentor_dana"))
        self.assertEqual(dana.get(path).status_code, 404)

    @patch("workspaces.management.commands.seed_demo.getpass", return_value=token_urlsafe(32))
    def test_release_lab(self, prompt):
        call_command("seed_demo", stdout=StringIO())
        for _ in range(2):
            call_command("seed_demo", release=True, stdout=StringIO())
        prompt.assert_called_once()
        lab = Workspace.objects.get(name="Release Lab")
        self.assertEqual(Task.objects.filter(workspace=lab).count(), 3)
        self.assertEqual(lab.channels.get(name="general").last_sequence, 1)
        alice = client_for(User.objects.get(username="mentor_alice"))
        self.assertEqual(alice.get(f"{ROOT}{lab.pk}/dashboard/").json()["summary"]["blocked"], 2)

    def test_frozen_contract(self):
        saved = json.loads((settings.BASE_DIR.parent / "docs/openapi.json").read_text(encoding="utf8"))
        live = self.client.get("/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json")
        self.assertEqual(live.status_code, 200)
        self.assertEqual(live.json(), saved)
