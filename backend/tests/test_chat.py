from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import connections
from django.test import TestCase, TransactionTestCase
from redis.exceptions import ConnectionError

from chat import limits
from chat.models import ChannelReadState, ChatMessage
from events.models import OutboxEvent
from events.outbox import consume, dispatch_batch
from workspaces.services import add_member, remove_member
from .test_tasks import Scenario
from .test_workspaces import client_for

TICKET = "/api/v1/realtime/ticket/"


def payload(**changes):
    return {"client_message_id": str(uuid4()), "body": "hello", **changes}


class ChatTests(Scenario, TestCase):
    def setUp(self):
        super().setUp()
        self.channels = self.root + "channels/"
        self.general = self.ws.channels.get(name="general")
        self.path = self.channels + f"{self.general.pk}/"
        self.messages = self.path + "messages/"

    def post(self, **changes):
        return self.worker.post(self.messages, payload(**changes), format="json")

    def test_admin_and_archived_history(self):
        outside = client_for(self.dan)
        self.assertEqual(outside.get(self.channels).status_code, 404)
        self.assertEqual(outside.post(self.messages, payload(), format="json").status_code, 404)
        self.assertEqual(self.worker.post(self.channels, {"name": "news"}, format="json").status_code, 403)
        self.assertEqual(self.admin.patch(self.path, {"name": "news"}, format="json").status_code, 409)
        self.assertEqual(self.admin.post(self.path + "archive/").status_code, 409)
        result = self.admin.post(self.channels, {"name": "News"}, format="json")
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(result.json()["name"], "news")
        url = self.channels + str(result.json()["id"]) + "/"
        self.assertEqual(self.admin.patch(url, {"archived_at": "now"}, format="json").status_code, 400)
        self.assertEqual(self.admin.patch(url, {"name": "updates"}, format="json").status_code, 200)
        self.assertEqual(self.worker.post(url + "messages/", payload(), format="json").status_code, 201)
        self.assertEqual(self.worker.post(url + "archive/").status_code, 403)
        self.assertEqual(self.admin.post(url + "archive/").json()["unread_count"], 0)
        self.assertEqual(self.admin.post(self.channels, {"name": "updates"}, format="json").status_code, 409)
        self.assertEqual(self.worker.post(url + "messages/", payload(), format="json").status_code, 409)
        self.assertEqual(self.worker.get(url + "messages/").json()["results"][0]["sequence"], 1)
        self.assertEqual(self.worker.get(self.channels).json()["count"], 1)
        self.assertEqual(self.worker.get(self.channels + "?include_archived=true").json()["count"], 2)

    def test_retries_mentions_and_scope(self):
        add_member(self.alice, self.ws.pk, username="dan")
        other = client_for(self.dan)
        data = payload(task_ref_id=self.ws.tasks.get().pk, mentioned_user_ids=[self.dan.pk])
        for expected in (201, 200):
            response = self.worker.post(self.messages, data, format="json")
            self.assertEqual(response.status_code, expected, response.content)
        self.assertEqual(self.worker.post(self.messages, {**data, "body": "changed"}, format="json").status_code, 409)
        self.assertEqual(other.post(self.messages, data, format="json").status_code, 404)
        row = other.get(self.messages).json()["results"][0]
        self.assertIsNone(row["task_ref"])
        self.assertTrue(row["task_ref_unavailable"])
        self.assertNotIn("client_message_id", row)
        self.assertEqual(OutboxEvent.objects.filter(event_type="CHAT_MENTIONED").count(), 1)
        dispatch_batch(consume)
        alert = other.get("/api/v1/notifications/?type=CHAT_MENTIONED").json()["results"][0]
        self.assertEqual(alert["target"]["type"], "CHANNEL")
        self.assertNotIn("hello", str(alert))

    def test_catchup_and_rejoin(self):
        for seq in range(1, 5):
            self.assertEqual(self.post().json()["sequence"], seq)
        latest = self.admin.get(self.messages + "?limit=2").json()
        self.assertEqual(latest["high_water_sequence"], 4)
        self.assertEqual(latest["next_before_sequence"], 3)
        older = self.admin.get(self.messages + "?before_sequence=3").json()
        self.assertEqual([m["sequence"] for m in older["results"]], [2, 1])
        page = self.admin.get(self.messages + "?after_sequence=1&limit=2").json()
        self.assertEqual([m["sequence"] for m in page["results"]], [2, 3])
        self.assertEqual(page["next_after_sequence"], 3)
        for q in ("after_sequence=1&before_sequence=3", "limit=101", "after_sequence=-1", "limit=1&limit=2"):
            self.assertEqual(self.admin.get(self.messages + "?" + q).status_code, 400)
        read = self.path + "read-state/"
        for seq in (3, 1):
            result = self.admin.put(read, {"last_read_sequence": seq}, format="json")
            self.assertEqual(result.json(), {"last_read_sequence": 3, "unread_count": 1})
        self.assertEqual(self.admin.put(read, {"last_read_sequence": 5}, format="json").status_code, 400)
        remove_member(self.alice, self.ws.pk, self.second.pk)
        self.assertFalse(ChannelReadState.objects.filter(user=self.bob).exists())
        add_member(self.alice, self.ws.pk, username="bob")
        self.assertEqual(self.reviewer.get(self.channels).json()["results"][0]["unread_count"], 0)
        self.assertEqual(len(self.reviewer.get(self.messages).json()["results"]), 4)

    def test_rollback_no_broadcast_and_burst(self):
        with self.assertLogs("common.errors"), patch("chat.services.emit", side_effect=RuntimeError()), self.captureOnCommitCallbacks() as callbacks:
            self.assertEqual(self.post(mentioned_user_ids=[self.alice.pk]).status_code, 500)
        self.assertFalse(callbacks)
        self.assertFalse(ChatMessage.objects.exists())
        self.assertEqual(self.post().json()["sequence"], 1)
        self.assertEqual(self.post(mentioned_user_ids=[self.dan.pk]).status_code, 400)
        self.assertEqual(self.post(body=" ").status_code, 400)
        self.assertEqual(self.post(sender=self.dan.pk).status_code, 400)
        self.assertEqual(self.post().status_code, 429)

    def test_ticket_single_use_and_outage(self):
        secret = self.worker.post(TICKET).json()["ticket"]
        barrier = Barrier(2)

        def take():
            barrier.wait(timeout=4)
            return limits.consume(secret)

        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(take) for _ in range(2)]
            self.assertEqual(sum(bool(job.result(timeout=8)) for job in jobs), 1)
        with patch("chat.limits.client", side_effect=ConnectionError()):
            self.assertEqual(self.worker.post(TICKET).status_code, 503)
            self.assertEqual(self.post().status_code, 503)
        self.assertFalse(ChatMessage.objects.exists())


class ChatRace(Scenario, TransactionTestCase):
    def test_simultaneous_sends(self):
        path = self.root + f"channels/{self.ws.channels.get().pk}/messages/"
        barrier = Barrier(3)
        duplicate = payload()

        def post(data):
            try:
                client = client_for(self.cara)
                barrier.wait(timeout=8)
                return client.post(path, data, format="json").status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(post, item) for item in (duplicate, duplicate, payload())]
            self.assertCountEqual([job.result(timeout=15) for job in jobs], [201, 201, 200])
        self.assertEqual(list(ChatMessage.objects.order_by("sequence").values_list("sequence", flat=True)), [1, 2])
        self.assertEqual(self.ws.channels.get().last_sequence, 2)
