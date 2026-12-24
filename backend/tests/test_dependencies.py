from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.db import IntegrityError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase

from activity.models import ActivityLog
from events.models import OutboxEvent
from tasks import services
from tasks.models import Task, TaskDependency
from workspaces.services import create_workspace
from .test_tasks import Scenario
from .test_workspaces import client_for


def pk(url):
    return int(url.rstrip("/").split("/")[-1])


def replace(client, url, *parents):
    return client.put(url + "dependencies/", {"prerequisite_ids": list(parents)}, format="json")


class DependencyTests(Scenario, TestCase):
    def test_private_blocker_and_collaborator_scope(self):
        private = self.create(title="Confidential", assigned_to=self.bob.pk)
        self.assertEqual(replace(self.worker, self.url, pk(private)).status_code, 403)
        self.assertEqual(replace(self.admin, self.url, pk(private)).status_code, 200)
        detail = self.worker.get(self.url).json()
        self.assertNotIn("Confidential", str(detail))
        self.assertNotIn("start", detail["allowed_actions"])
        self.assertEqual(detail["dependencies"], {"hidden_unmet_count": 1, "prerequisites": [], "is_blocked": True})
        self.assertEqual(self.worker.post(self.url + "start/").json()["code"], "blocked_task")
        self.assertEqual(self.worker.get(private + "dependencies/").status_code, 404)
        self.assertEqual(client_for(self.dan).get(self.root + "dependency-graph/").status_code, 404)
        graph = self.root + "dependency-graph/"
        data = self.worker.get(graph).json()
        self.assertEqual(data["scope"], "PERSONAL_PARTICIPATION")
        self.assertEqual(data["edges"], [])
        self.assertEqual([n["hidden_unmet_count"] for n in data["nodes"]], [1])
        self.assertEqual(self.worker.get(graph, {"root_task_id": pk(private)}).status_code, 404)
        self.admin.put(private + "collaborators/", {"user_ids": [self.cara.pk]}, format="json")
        data = self.worker.get(graph).json()
        self.assertEqual(data["edges"], [{"task_id": pk(self.url), "prerequisite_id": pk(private)}])
        self.assertFalse(any(n["hidden_unmet_count"] for n in data["nodes"]))
        self.assertEqual(self.worker.get(self.tasks + "?blocked=true").json()["results"][0]["unmet_prerequisite_count"], 1)
        self.assertEqual(self.worker.get(self.tasks + "?blocked=false").json()["count"], 1)
        self.assertEqual(self.worker.get(self.tasks + "?blocked=1").status_code, 400)

    def test_candidate_cycle_and_bounded_graph(self):
        a = self.url
        b = self.create(prerequisite_ids=[pk(a)])
        c = self.create(prerequisite_ids=[pk(b)])
        self.assertEqual(replace(self.admin, a, pk(c)).json()["code"], "dependency_cycle")
        self.assertEqual(replace(self.admin, b, pk(c)).status_code, 409)
        self.assertEqual(replace(self.admin, a, pk(a)).status_code, 409)
        self.assertEqual(TaskDependency.objects.count(), 2)
        graph = self.root + "dependency-graph/"
        for params in ("limit=201", "depth=6", "limit=1&limit=2", "admin=true"):
            self.assertEqual(self.admin.get(graph + "?" + params).status_code, 400)
        data = self.admin.get(graph, {"root_task_id": pk(c), "depth": 1}).json()
        self.assertEqual({n["id"] for n in data["nodes"]}, {pk(b), pk(c)})
        data = self.admin.get(graph, {"root_task_id": pk(c), "limit": 1}).json()
        self.assertTrue(data["truncated"])
        self.assertEqual(data["nodes"][0]["id"], pk(c))
        self.assertEqual(data["nodes"][0]["hidden_unmet_count"], 0)
        self.assertEqual(replace(self.admin, b, pk(a)).status_code, 200)
        self.assertEqual(ActivityLog.objects.filter(action="DEPENDENCIES_UPDATED").count(), 2)

    def test_invalid_edges_and_create_rollback(self):
        other = create_workspace(self.alice, name="Other")
        foreign = Task.objects.create(workspace=other, created_by=self.alice, assigned_to=self.alice,
                                      deadline="2026-01-01", title="Other")
        for ids in ([1, 1], [True], ["1"], [0], list(range(1, 52))):
            self.assertEqual(replace(self.admin, self.url, *ids).status_code, 400)
        self.assertEqual(replace(self.admin, self.url, foreign.pk).status_code, 404)
        response = self.admin.post(self.tasks, {**self.data, "prerequisite_ids": [foreign.pk]}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.ws.tasks.count(), 1)
        self.assertEqual(self.admin.patch(self.url, {"prerequisite_ids": []}, format="json").status_code, 400)
        self.start()
        self.assertEqual(replace(self.admin, self.url).json()["code"], "dependency_target_not_todo")
        other_url = self.create()
        # Simulate inconsistent imported data to exercise the defensive submit guard.
        TaskDependency.objects.create(task_id=pk(self.url), depends_on_id=pk(other_url), created_by=self.alice)
        for parent in (self.url, other_url):
            with self.assertRaises(IntegrityError), transaction.atomic():
                TaskDependency.objects.create(task_id=pk(self.url), depends_on_id=pk(parent), created_by=self.alice)
        result = self.worker.post(self.url + "submit/", {"notes": "Ready"}, format="json")
        self.assertEqual(result.json()["code"], "blocked_task")

    def test_repeated_unlock_and_atomic_outbox(self):
        child = self.create(prerequisite_ids=[pk(self.url)])
        with self.assertLogs("common.errors", level="ERROR"), patch("tasks.dependencies.emit", side_effect=RuntimeError):
            self.assertEqual(replace(self.admin, child).status_code, 500)
        self.assertTrue(TaskDependency.objects.exists())
        for _ in range(2):
            self.assertFalse(replace(self.admin, child).json()["is_blocked"])
            self.assertFalse(replace(self.admin, child).json()["is_blocked"])
            self.assertTrue(replace(self.admin, child, pk(self.url)).json()["is_blocked"])
        self.assertEqual(ActivityLog.objects.filter(action="TASK_UNBLOCKED").count(), 2)
        self.assertEqual(OutboxEvent.objects.filter(event_type="TASK_UNBLOCKED").count(), 2)
        self.assertEqual(self.admin.delete(child).status_code, 204)
        self.assertEqual(replace(self.admin, self.url, pk(child)).status_code, 404)
        self.assertEqual(self.admin.delete(self.url).status_code, 204)

    def test_last_approval_unlocks_only_direct_children_and_invalidates_cache(self):
        second = self.create()
        child = self.create(prerequisite_ids=[pk(self.url), pk(second)], assigned_to=self.bob.pk,
                            collaborator_ids=[self.alice.pk])
        self.create(prerequisite_ids=[pk(child)])
        dash = self.root + "dashboard/"
        self.assertEqual(self.admin.get(dash).json()["collaborating_on"]["blocked"], 1)
        self.assertEqual(self.reviewer.get(dash).json()["assigned_to_me"]["blocked"], 1)
        for index, url in enumerate([self.url, second]):
            self.start(url)
            attempt = self.submit(url=url)
            with self.captureOnCommitCallbacks(execute=True):
                response = self.admin.post(url + "approve/", {"submission_id": attempt}, format="json")
            self.assertEqual(response.status_code, 200, response.content)
            self.assertEqual(self.admin.delete(url).json()["code"], "task_has_dependents")
            self.assertEqual(self.admin.get(dash).json()["summary"]["blocked"], 2 - index)
            self.assertEqual(self.admin.get(dash).json()["collaborating_on"]["blocked"], 1 - index)
            self.assertEqual(self.reviewer.get(dash).json()["assigned_to_me"]["blocked"], 1 - index)
        self.assertEqual(self.admin.get(child).json()["status"], "TODO")
        event = OutboxEvent.objects.get(event_type="TASK_UNBLOCKED")
        self.assertEqual(event.aggregate_id, str(pk(child)))
        self.assertEqual(set(event.payload["candidate_ids"]), {self.bob.pk, self.alice.pk})
        self.start(child, self.reviewer)


class DependencyRaceTests(Scenario, TransactionTestCase):
    def test_opposite_edges_cannot_both_commit(self):
        other = self.create()
        barrier = Barrier(2)

        pids = set()
        lock = services.lock_workspace

        def synchronized_lock(actor, workspace_id):
            # Synchronize inside the actual request transaction, after authentication.
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '5s'")
                cursor.execute("SELECT pg_backend_pid()")
                pids.add(cursor.fetchone()[0])
            barrier.wait(timeout=8)
            return lock(actor, workspace_id)

        def compete(child, parent):
            try:
                response = replace(client_for(self.alice), child, pk(parent))
                return response.status_code, response.json().get("code")
            finally:
                connections.close_all()

        with patch("tasks.services.lock_workspace", synchronized_lock), ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(compete, self.url, other), pool.submit(compete, other, self.url)]
            results = [f.result(timeout=15) for f in futures]
        self.assertEqual(len(pids), 2)
        self.assertCountEqual(results, [(200, None), (409, "dependency_cycle")])
        self.assertEqual(TaskDependency.objects.count(), 1)
        self.assertEqual(ActivityLog.objects.filter(action="DEPENDENCIES_UPDATED").count(), 1)
