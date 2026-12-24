import os
from datetime import timedelta
from time import time
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.core.cache import caches
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from redis import Redis
from redis.exceptions import ConnectionError
from rest_framework.test import APIClient

from dashboard.cache import metric_key, redis_key
from dashboard.invalidation import invalidate_after_commit
from dashboard.selectors import dashboard
from tasks import services
from tasks.dates import business_today
from tasks.models import Decision, Task
from workspaces.services import add_member, change_role, create_workspace, remove_member
from .test_tasks import Scenario
from .test_workspaces import client_for


class ReadTests(Scenario, TestCase):
    def setUp(self):
        super().setUp()
        self.today = business_today()
        self.dash = self.root + "dashboard/"
        self.cache = caches["dashboard"]

    def test_filter_scope_and_ordering(self):
        a = self.create(title="Private", description="Shared Schema", priority="HIGH",
                        assigned_to=self.alice.pk, deadline=str(self.today))
        b = self.create(title="Due", priority="LOW", deadline=str(self.today))
        first, second, third = [int(url.split("/")[-2]) for url in (self.url, a, b)]

        def ids(client, **params):
            response = client.get(self.tasks, params)
            self.assertEqual(response.status_code, 200, response.content)
            return [row["id"] for row in response.json()["results"]]

        self.assertEqual(ids(self.admin), [third, second, first])
        self.assertEqual(ids(self.admin, search="sCheMA"), [second, first])
        self.assertEqual(ids(self.worker, search="SCHEMA", assigned_to_me="false"), [first])
        self.assertEqual(ids(self.admin, assigned_to_me="true"), [second])
        self.assertEqual(ids(self.admin, assignee=self.cara.pk), [third, first])
        self.assertEqual(ids(self.admin, priority="HIGH", status="TODO"), [second])
        self.assertEqual(ids(self.admin, ordering="priority"), [third, first, second])
        self.assertEqual(ids(self.admin, ordering="-priority"), [second, first, third])
        self.assertEqual(ids(self.admin, ordering="deadline"), [first, second, third])
        self.assertEqual(ids(self.admin, ordering="-deadline"), [third, second, first])
        self.assertEqual(ids(self.admin, ordering="created_at", page=2, page_size=1), [second])
        self.assertEqual(ids(self.admin, deadline_from=self.today, deadline_to=self.today), [third, second])
        self.assertEqual(ids(self.admin, overdue="true"), [first])
        self.assertEqual(ids(self.admin, overdue="false"), [third, second])
        self.assertEqual(self.worker.get(self.tasks, {"assignee": self.cara.pk}).status_code, 403)
        self.assertEqual(self.worker.get(self.tasks, {"page": 99}).status_code, 404)
        self.assertEqual(self.admin.get(self.tasks, {"page_size": 500}).status_code, 200)

    def test_bad_inputs_and_activity_scope(self):
        for query in ("overdue=0", "status=INVALID", "assignee=-1", "priority=low",
                      "search=", "status=TODO&status=SUBMITTED", "ordering=assigned_to",
                      "deadline_from=2026-02-30", "deadline_from=2026-01-02&deadline_to=2026-01-01",
                      "page=0", "page=last", "page_size=1.2", "assigned_to_me=yes", "unknown=1"):
            with self.subTest(query=query):
                self.assertEqual(self.admin.get(self.tasks + "?" + query).status_code, 400)
        other = self.create(assigned_to=self.alice.pk)
        params = {"task_id": other.split("/")[-2], "action": "TASK_CREATED"}
        feed = self.root + "activity/"
        self.assertEqual(self.worker.get(feed, params).json()["count"], 0)
        self.assertEqual(self.admin.get(feed, params).json()["count"], 1)
        self.assertEqual(self.admin.get(feed + "?task_id=bad").status_code, 400)

    def test_counts_and_role_isolation(self):
        self.start()
        self.submit()
        approved = self.create()
        self.start(approved)
        pk = self.submit(url=approved)
        self.admin.post(approved + "approve/", {"submission_id": pk}, format="json")
        self.create(assigned_to=self.alice.pk, deadline=str(self.today))
        self.admin.delete(self.create())
        result = self.admin.get(self.dash)
        self.assertEqual(result.status_code, 200, result.content)
        data = result.json()
        self.assertEqual(data["as_of_date"], str(self.today))
        self.assertEqual(data["scope"], "WORKSPACE")
        self.assertEqual(data["summary"], dict(total=3, pending=2, completed=1, overdue=1, blocked=0,
                                               awaiting_approval=1, completion_rate=33.3))
        self.assertEqual(data["assigned_to_me"]["total"], 1)
        self.assertEqual(data["assigned_to_me"]["overdue"], 0)
        own = self.worker.get(self.dash).json()
        self.assertEqual(own["scope"], "PERSONAL")
        self.assertEqual(own["summary"], own["assigned_to_me"])
        self.assertEqual(own["summary"]["total"], 2)
        self.assertEqual(own["summary"]["completion_rate"], 50.0)
        self.assertEqual(self.worker.get(self.tasks + "?overdue=true").json()["count"], 1)
        with patch.object(self.cache, "get") as read:
            self.assertEqual(client_for(self.dan).get(self.dash).status_code, 404)
            read.assert_not_called()
        empty = create_workspace(self.alice, name="Empty")
        self.assertEqual(dashboard(self.alice, empty.pk)["summary"]["completion_rate"], 0)

    def test_real_cache_keys_ttl_query_counts_and_demotion(self):
        key = metric_key(self.ws.pk, self.today)
        mine = metric_key(self.ws.pk, self.today, self.bob.pk)
        self.assertEqual(key, f"nexus:v3:dashboard:w:{self.ws.pk}:all:{self.today}")
        self.assertEqual(mine, f"nexus:v3:dashboard:w:{self.ws.pk}:u:{self.bob.pk}:{self.today}")
        self.assertEqual(redis_key(key, "", 1), key)
        with self.assertNumQueries(3):
            cold = dashboard(self.bob, self.ws.pk)
        with self.assertNumQueries(1):
            self.assertEqual(dashboard(self.bob, self.ws.pk), cold)
        with self.assertNumQueries(2):
            dashboard(self.cara, self.ws.pk)
        self.assertEqual(self.cache.get(key), cold["summary"])
        self.assertEqual(self.cache.get(mine)["assigned_to_me"], cold["assigned_to_me"])
        with Redis.from_url(settings.CACHES["dashboard"]["LOCATION"]) as redis:
            self.assertIn(redis.ttl(self.cache.make_key(key)), range(1, 61))
        with self.captureOnCommitCallbacks(execute=True):
            change_role(self.alice, self.ws.pk, self.second.pk, role="MEMBER")
        self.assertIsNone(self.cache.get(key))
        self.assertIsNone(self.cache.get(mine))
        self.assertEqual(dashboard(self.bob, self.ws.pk)["summary"]["total"], 0)
        with self.captureOnCommitCallbacks(execute=True):
            remove_member(self.alice, self.ws.pk, self.second.pk)
        self.assertIsNone(self.cache.get(mine))
        self.assertEqual(self.reviewer.get(self.dash).status_code, 404)

    def test_task_invalidation_and_rollback(self):
        task = Task.objects.get()
        all_key = metric_key(self.ws.pk, self.today)
        previous = metric_key(self.ws.pk, self.today, self.cara.pk)
        new = metric_key(self.ws.pk, self.today, self.bob.pk)
        dashboard(self.cara, self.ws.pk)
        dashboard(self.bob, self.ws.pk)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with transaction.atomic():
                services.update_task(self.alice, self.ws.pk, task.pk, assigned_to=self.bob.pk)
                transaction.set_rollback(True)
        self.assertFalse(callbacks)
        for key in (all_key, previous, new):
            self.assertIsNotNone(self.cache.get(key))
        with self.captureOnCommitCallbacks(execute=True):
            services.update_task(self.alice, self.ws.pk, task.pk, assigned_to=self.bob.pk)
        for key in (all_key, previous, new):
            self.assertIsNone(self.cache.get(key))

        def mutate(function, user, **kwargs):
            dashboard(self.bob, self.ws.pk)
            with self.captureOnCommitCallbacks(execute=True):
                result = function(user, self.ws.pk, task.pk, **kwargs)
                self.assertIsNotNone(self.cache.get(all_key))
            self.assertIsNone(self.cache.get(all_key))
            self.assertIsNone(self.cache.get(new))
            return result

        mutate(services.update_task, self.alice, deadline=self.today)
        mutate(services.start_task, self.bob)
        mutate(services.update_task, self.bob, progress_notes="Progress")
        for decision in (Decision.REJECTED, Decision.APPROVED):
            _, attempt = mutate(services.submit_task, self.bob, notes="Ready")
            mutate(services.review_task, self.alice, submission_id=attempt.pk, decision=decision, feedback="Review")
        mutate(services.delete_task, self.alice)
        self.assertEqual(dashboard(self.bob, self.ws.pk)["summary"]["total"], 0)

    def test_creation_and_membership_invalidation(self):
        workspace_key = metric_key(self.ws.pk, self.today)
        personal_key = metric_key(self.ws.pk, self.today, self.cara.pk)
        dashboard(self.alice, self.ws.pk)
        dashboard(self.cara, self.ws.pk)
        with self.captureOnCommitCallbacks(execute=True):
            self.create()
        self.assertIsNone(self.cache.get(workspace_key))
        self.assertIsNone(self.cache.get(personal_key))
        dashboard(self.alice, self.ws.pk)
        affected = metric_key(self.ws.pk, self.today, self.dan.pk)
        self.cache.set(affected, {"total": 90}, timeout=60)
        with self.captureOnCommitCallbacks(execute=True):
            add_member(self.alice, self.ws.pk, username=self.dan.username)
        self.assertIsNone(self.cache.get(workspace_key))
        self.assertIsNone(self.cache.get(affected))
        self.assertEqual(dashboard(self.dan, self.ws.pk)["summary"]["total"], 0)

    def test_throttle_boundaries_and_shared_store(self):
        # Start one request below each limit, then switch clients with the same identity.
        cache = caches["default"]
        for scope, limit in (("login", 10), ("register", 5), ("refresh", 30)):
            addr = str(uuid4())
            path = f"/api/v1/auth/{scope}/"
            cache.set(f"throttle_{scope}_{addr}", [time()] * (limit - 1), 60)
            result = APIClient(enforce_csrf_checks=True, REMOTE_ADDR=addr).post(path)
            self.assertEqual(result.status_code, 403)
            result = APIClient(enforce_csrf_checks=True, REMOTE_ADDR=addr).post(path)
            self.assertEqual(result.status_code, 429)
            self.assertIn("Retry-After", result)
        cache.set(f"throttle_user_{self.cara.pk}", [time()] * 119, 60)
        self.assertEqual(self.worker.get(self.tasks).status_code, 200)
        self.assertEqual(client_for(self.cara).get(self.dash).status_code, 429)
        self.assertEqual(self.admin.get(self.dash).status_code, 200)
        self.assertNotEqual(settings.CACHES["default"]["LOCATION"], os.environ["REDIS_URL"])

    def test_midnight_and_cache_outage(self):
        tomorrow = self.today + timedelta(days=1)
        keys = [metric_key(self.ws.pk, day, user) for day in (self.today, tomorrow)
                for user in (None, self.cara.pk)]
        self.cache.set_many(dict.fromkeys(keys, {"total": 42}), timeout=60)
        with patch("dashboard.invalidation.business_today", side_effect=[self.today, tomorrow]):
            with self.captureOnCommitCallbacks(execute=True):
                invalidate_after_commit(self.ws.pk, self.cara.pk)
        self.assertFalse(self.cache.get_many(keys))
        for method in ("get", "set"):
            with patch.object(self.cache, method, side_effect=ConnectionError), self.assertLogs("dashboard.cache"):
                self.assertEqual(self.worker.get(self.dash).json()["summary"]["total"], 1)
        with patch.object(self.cache, "delete_many", side_effect=ConnectionError), self.assertLogs("dashboard.cache"):
            with self.captureOnCommitCallbacks(execute=True):
                self.start()
        self.assertEqual(Task.objects.get().status, "IN_PROGRESS")
        with patch.object(caches["default"], "get", side_effect=ConnectionError):
            self.assertEqual(self.worker.get(self.dash).status_code, 503)

    def test_no_per_row_queries(self):
        for size in (1, 20):
            if size == 20:
                for i in range(19):
                    self.create(title=f"Task {i}")
            for path in (self.tasks, self.root + "activity/"):
                with CaptureQueriesContext(connection) as captured:
                    response = self.admin.get(path)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(len(captured), 5 if path == self.tasks else 4, captured.captured_queries)
                self.assertEqual(len(response.json()["results"]), min(20, response.json()["count"]))

    def test_public_demo_is_isolated(self):
        path = "/api/v1/demo/"
        client = APIClient()
        with self.assertNumQueries(0):
            sample = client.get(path)
        self.assertEqual(sample.status_code, 200)
        self.assertEqual(set(sample.json()), {"name", "tasks"})
        self.assertEqual(sample.json(), self.admin.get(path).json())
        self.assertEqual(client.post(path, {}).status_code, 405)

    def test_schema_and_docs(self):
        client = APIClient()
        schema = client.get("/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json")
        self.assertEqual(schema.status_code, 200)
        paths = schema.data["paths"]
        self.assertEqual(sum(len(ops) for ops in paths.values()), 55)
        self.assertEqual(client.get("/api/docs/").status_code, 200)
        params = paths["/api/v1/workspaces/{workspace_id}/tasks/"]["get"]["parameters"]
        self.assertEqual({p["name"] for p in params}, {"workspace_id", "page", "page_size", "ordering",
                         "search", "status", "priority", "assignee", "deadline_from", "deadline_to",
                         "assigned_to_me", "overdue", "blocked", "participation"})
        self.assertEqual(set(self.admin.get(self.dash).json()),
                         set(schema.data["components"]["schemas"]["DashboardOutput"]["properties"]))
