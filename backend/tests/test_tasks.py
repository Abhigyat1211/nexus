from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from django.db import IntegrityError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from activity.models import Action, ActivityLog
from activity.selectors import visible_activity
from tasks import services
from tasks.models import Decision, Status, Submission, Task
from workspaces.models import Role
from workspaces.services import add_member, create_workspace
from .test_workspaces import ROOT, account, client_for


class Scenario:
    def setUp(self):
        self.alice, self.bob, self.cara, self.dan = map(account, ("alice", "bob", "cara", "dan"))
        self.ws = create_workspace(self.alice, name="Engineering")
        self.second = add_member(self.alice, self.ws.pk, username="bob", role=Role.ADMIN)
        self.member = add_member(self.alice, self.ws.pk, username="cara")
        self.admin = client_for(self.alice)
        self.reviewer = client_for(self.bob)
        self.worker = client_for(self.cara)
        self.root = f"{ROOT}{self.ws.pk}/"
        self.tasks = self.root + "tasks/"
        self.data = {"title": "Schema", "assigned_to": self.cara.pk, "deadline": "2020-05-01"}
        self.url = self.create()

    def create(self, **changes):
        result = self.admin.post(self.tasks, {**self.data, **changes}, format="json")
        self.assertEqual(result.status_code, 201, result.content)
        self.assertIsNone(result.json()["current_submission"])
        self.assertEqual(result.json()["status"], "TODO")
        return f'{self.tasks}{result.json()["id"]}/'

    def start(self, url=None, client=None):
        response = (client or self.worker).post((url or self.url) + "start/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["status"], "IN_PROGRESS")

    def submit(self, notes="Ready", url=None, client=None):
        response = (client or self.worker).post((url or self.url) + "submit/", {"notes": notes}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()
        self.assertEqual(result["task"]["current_submission"], result["submission"])
        self.assertEqual(result["submission"]["decision"], "PENDING")
        return result["submission"]["id"]


class TaskTests(Scenario, TestCase):
    def test_crud_scope_and_activity(self):
        other = self.create(assigned_to=self.bob.pk)
        self.assertEqual(self.admin.get(self.tasks + "?page_size=1").json()["count"], 2)
        page = self.worker.get(self.tasks).json()
        self.assertEqual(page["count"], 1)
        self.assertTrue(page["results"][0]["is_overdue"])
        self.assertNotIn("email", page["results"][0]["assigned_to"])
        self.assertEqual(self.worker.get(other).status_code, 404)
        self.assertEqual(self.worker.post(self.tasks, self.data, format="json").status_code, 403)
        self.assertEqual(self.worker.delete(self.url).status_code, 403)
        self.assertEqual(self.worker.patch(self.url, {"title": "X"}, format="json").status_code, 403)
        self.assertEqual(self.admin.post(self.url + "start/").status_code, 403)
        self.assertEqual(self.worker.post(self.url + "submit/", {"notes": "early"}, format="json").status_code, 409)
        self.assertEqual(self.worker.patch(self.url, {"progress_notes": "early"}, format="json").status_code, 409)
        fields = {"title": "New", "priority": "HIGH", "description": "Updated", "deadline": "2030-01-01"}
        result = self.reviewer.patch(self.url, fields, format="json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["priority"], "HIGH")
        task = Task.objects.get(title="New")
        self.assertEqual(list(task.activity_logs.order_by("id").values_list("action", flat=True)),
                         ["TASK_CREATED", "TASK_ASSIGNED", "TASK_UPDATED"])
        self.assertEqual(self.admin.delete(self.url).status_code, 204)
        self.assertEqual(self.admin.get(self.url).status_code, 404)
        self.assertEqual(self.admin.get(self.url + "submissions/").status_code, 404)
        self.assertEqual(self.admin.get(self.tasks).json()["count"], 1)
        task.refresh_from_db()
        self.assertIsNotNone(task.deleted_at)
        event = visible_activity(self.alice, self.ws.pk).get(task=task, action=Action.TASK_DELETED)
        self.assertEqual(event.details["task_title"], "New")
        self.assertFalse(visible_activity(self.cara, self.ws.pk).filter(task=task).exists())
        history = f"{self.root}activity/?task_id={task.pk}"
        page = self.admin.get(history).json()
        self.assertEqual(page["count"], 4)
        self.assertEqual(page["results"][0]["action"], "TASK_DELETED")
        self.assertNotIn("email", page["results"][0]["actor"])
        self.assertEqual(self.worker.get(history).json()["count"], 0)
        self.assertEqual(client_for(self.dan).get(history).status_code, 404)
        self.assertEqual(self.admin.get(history + "&action=INVALID").status_code, 400)

    def test_validation_and_foreign_ids(self):
        foreign = create_workspace(self.dan, name="Elsewhere")
        foreign_url = self.url.replace(self.root, f"{ROOT}{foreign.pk}/")
        self.assertEqual(client_for(self.dan).get(foreign_url).status_code, 404)
        self.assertEqual(client_for(self.dan).get(self.tasks).status_code, 404)
        for data in [{}, {"status": "APPROVED"}, {"assigned_to": True}, {"assigned_to": self.dan.pk},
                     {"priority": "URGENT"}, {"created_by": self.alice.pk}, {"workspace": foreign.pk},
                     {"deadline": "2020-02-30"}, {"deadline": "20200102"},
                     {"assigned_to": self.bob.pk, "progress_notes": "x"}]:
            self.assertEqual(self.admin.patch(self.url, data, format="json").status_code, 400)
        self.assertEqual(self.worker.post(self.url + "start/", {"actor": 1}, format="json").status_code, 400)
        self.start()
        self.assertEqual(self.worker.post(self.url + "start/").status_code, 409)
        self.assertEqual(self.worker.post(self.url + "submit/", {"notes": " "}, format="json").status_code, 400)
        attempt = self.submit()
        other = self.create()
        for url, pk in [(other, attempt), (self.url, attempt + 100)]:
            result = self.admin.post(url + "approve/", {"submission_id": pk}, format="json")
            self.assertEqual(result.status_code, 404)
        self.assertEqual(self.worker.post(self.url + "approve/", {"submission_id": attempt}, format="json").status_code, 403)

    def test_rejections_resubmissions_and_terminal_approval(self):
        self.start()
        for number in (1, 2):
            old = self.submit(f"Draft {number}")
            payload = {"submission_id": old}
            self.assertEqual(self.admin.delete(self.url).status_code, 409)
            self.assertEqual(self.admin.patch(self.url, {"title": "change"}, format="json").status_code, 409)
            for invalid in [payload, {**payload, "feedback": "   "}]:
                self.assertEqual(self.admin.post(self.url + "reject/", invalid, format="json").status_code, 400)
            result = self.admin.post(self.url + "reject/", {**payload, "feedback": "Revise"}, format="json")
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["task"]["status"], "IN_PROGRESS")
            self.assertEqual(self.worker.get(self.url).json()["current_submission"]["decision"], "REJECTED")
        latest = self.submit("Final")
        self.assertEqual(self.admin.post(self.url + "approve/", payload, format="json").status_code, 409)
        payload = {"submission_id": latest}
        result = self.reviewer.post(self.url + "approve/", payload, format="json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["task"]["approved_at"], result.json()["submission"]["reviewed_at"])
        self.assertFalse(result.json()["task"]["is_overdue"])
        self.assertEqual(self.admin.post(self.url + "approve/", payload, format="json").status_code, 409)
        self.assertEqual(self.admin.patch(self.url, {"priority": "LOW"}, format="json").status_code, 409)
        page = self.worker.get(self.url + "submissions/?page_size=2").json()
        self.assertEqual(page["count"], 3)
        self.assertEqual([item["attempt_number"] for item in page["results"]], [3, 2])
        self.assertEqual(list(Submission.objects.order_by("attempt_number").values_list("notes", "decision")),
                         [("Draft 1", "REJECTED"), ("Draft 2", "REJECTED"), ("Final", "APPROVED")])
        self.assertEqual(Task.objects.get().submission_version, 3)
        self.assertEqual(self.admin.delete(self.url).status_code, 204)
        self.assertEqual(Submission.objects.count(), 3)

    def test_two_workspaces_same_actor_and_foreign_attempt(self):
        self.start()
        pk = self.submit()
        other = create_workspace(self.alice, name="Other")
        add_member(self.alice, other.pk, username="cara")
        base = f"{ROOT}{other.pk}/tasks/"
        result = self.admin.post(base, self.data, format="json")
        other_url = f'{base}{result.json()["id"]}/'
        self.start(other_url)
        other_pk = self.submit(url=other_url)
        self.assertEqual(self.admin.get(self.url.replace(self.tasks, base)).status_code, 404)
        for url, foreign_pk in [(other_url, pk), (self.url, other_pk)]:
            response = self.admin.post(url + "approve/", {"submission_id": foreign_pk}, format="json")
            self.assertEqual(response.status_code, 404)
        self.assertEqual(Submission.objects.filter(decision=Decision.PENDING).count(), 2)

    def test_workflow_quota_shared_across_actions(self):
        self.start()
        for _ in range(29):
            self.assertEqual(self.worker.post(self.url + "start/").status_code, 409)
        limited = self.worker.post(self.url + "submit/", {"notes": "Final"}, format="json")
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited)
        self.assertEqual(self.worker.get(self.url).status_code, 200)

    def test_reassign_and_remove(self):
        path = f"{self.root}members/{self.member.pk}/"
        self.assertEqual(self.admin.delete(path).status_code, 409)
        self.start()
        attempt = self.submit()
        self.assertEqual(self.admin.delete(path).status_code, 409)
        self.admin.post(self.url + "reject/", {"submission_id": attempt, "feedback": "Redo"}, format="json")
        self.assertEqual(self.admin.delete(path).status_code, 409)
        notes = self.worker.patch(self.url, {"progress_notes": "Drafting"}, format="json")
        self.assertEqual(notes.json()["progress_notes"], "Drafting")
        with patch("dashboard.invalidation.dashboard_invalidated.send_robust") as notify:
            with self.captureOnCommitCallbacks(execute=True):
                result = self.admin.patch(self.url, {"assigned_to": self.bob.pk}, format="json")
                notify.assert_not_called()
            self.assertEqual(notify.call_args.kwargs["user_ids"], {self.cara.pk, self.bob.pk})
        self.assertEqual(result.json()["status"], "IN_PROGRESS")
        self.assertEqual(result.json()["progress_notes"], "")
        self.assertEqual(self.worker.get(self.url + "submissions/").status_code, 404)
        self.assertEqual(self.reviewer.get(self.url + "submissions/").json()["count"], 1)
        self.assertEqual(self.admin.delete(path).status_code, 204)

    def test_admin_assignee_and_orphan_guard(self):
        path = f"{self.root}members/{self.second.pk}/"
        url = self.create(assigned_to=self.alice.pk)
        self.start(url, self.admin)
        self.assertEqual(self.admin.delete(path).status_code, 204)
        self.assertEqual(self.admin.post(url + "submit/", {"notes": "X"}, format="json").status_code, 409)
        added = add_member(self.alice, self.ws.pk, username="bob", role=Role.ADMIN)
        path = f"{self.root}members/{added.pk}/"
        attempt = self.submit(url=url, client=self.admin)
        self.assertEqual(self.admin.post(url + "approve/", {"submission_id": attempt}, format="json").status_code, 403)
        self.assertEqual(self.admin.delete(path).json()["code"], "orphan_review")
        self.assertEqual(self.admin.patch(path, {"role": "MEMBER"}, format="json").status_code, 409)
        self.assertEqual(self.reviewer.post(url + "approve/", {"submission_id": attempt}, format="json").status_code, 200)

    def test_failed_review_log_rolls_back(self):
        self.start()
        pk = self.submit()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with patch("tasks.services.record_event", side_effect=RuntimeError("log failed")):
                with self.assertRaises(RuntimeError):
                    services.review_task(self.alice, self.ws.pk, Task.objects.get().pk,
                                         submission_id=pk, decision=Decision.APPROVED)
        self.assertEqual(callbacks, [])
        self.assertEqual(Task.objects.get().status, Status.SUBMITTED)
        self.assertEqual(Submission.objects.get().decision, Decision.PENDING)
        self.assertFalse(ActivityLog.objects.filter(action=Action.TASK_APPROVED).exists())

    def test_database_guards(self):
        self.start()
        self.submit()
        task = Task.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Submission.objects.create(task=task, attempt_number=2, submitted_by=self.cara, notes="Another")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Task.objects.update(status=Status.APPROVED)
        final = dict(task=task, submitted_by=self.cara, reviewed_at=timezone.now(), notes="Final",
                     decision=Decision.APPROVED, reviewed_by=self.alice)
        Submission.objects.create(**final, attempt_number=2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Submission.objects.create(**final, attempt_number=3)

class ReviewRaceTests(Scenario, TransactionTestCase):
    def race(self, first_action, second_action):
        self.start()
        attempt_id = self.submit()
        first_holds_locks, second_started, release = Event(), Event(), Event()
        pids = {}
        real_record = services.record_event
        real_lock = services.lock_workspace

        def observed_lock(actor, workspace_id):
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '12s'")
                cursor.execute("SELECT pg_backend_pid()")
                pids[actor.pk] = cursor.fetchone()[0]
            if actor.pk == self.bob.pk:
                second_started.set()
            return real_lock(actor, workspace_id)

        def pause_before_commit(workspace, actor, action, **details):
            real_record(workspace, actor, action, **details)
            if actor.pk == self.alice.pk:
                first_holds_locks.set()
                if not release.wait(timeout=10):
                    raise TimeoutError("Timed out waiting for second review")

        def post(user, action):
            try:
                data = {"submission_id": attempt_id, "feedback": "Review"}
                return client_for(user).post(self.url + action + "/", data, format="json")
            finally:
                connections.close_all()

        with patch("tasks.services.lock_workspace", observed_lock), patch(
            "tasks.services.record_event", pause_before_commit
        ), ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(post, self.alice, first_action)
            try:
                self.assertTrue(first_holds_locks.wait(timeout=5))
                second = pool.submit(post, self.bob, second_action)
                self.assertTrue(second_started.wait(timeout=5))
                # Prove PostgreSQL actually blocked the second connection before releasing the first.
                until = monotonic() + 4
                with connection.cursor() as cursor:
                    while monotonic() < until:
                        cursor.execute("SELECT pg_blocking_pids(%s)", [pids[self.bob.pk]])
                        if pids[self.alice.pk] in cursor.fetchone()[0]:
                            break
                        sleep(0.02)
                    else:
                        self.fail("Second database session never waited on the first")
            finally:
                release.set()
            self.assertEqual(first.result(timeout=10).status_code, 200)
            loser = second.result(timeout=10)
            self.assertEqual(loser.status_code, 409)
            self.assertEqual(loser.json()["code"], "submission_already_reviewed")

        attempt = Submission.objects.get()
        approved = first_action == "approve"
        self.assertEqual(attempt.reviewed_by_id, self.alice.pk)
        self.assertEqual(attempt.decision, Decision.APPROVED if approved else Decision.REJECTED)
        self.assertEqual(Task.objects.get().status, Status.APPROVED if approved else Status.IN_PROGRESS)
        event = ActivityLog.objects.get(action__in=[Action.TASK_APPROVED, Action.TASK_REJECTED])
        self.assertEqual(event.details["submission_id"], attempt_id)
        self.assertEqual(event.action, Action.TASK_APPROVED if approved else Action.TASK_REJECTED)

    def test_approve_vs_approve(self):
        self.race("approve", "approve")

    def test_approve_vs_reject(self):
        self.race("approve", "reject")

    def test_reject_vs_reject(self):
        self.race("reject", "reject")
