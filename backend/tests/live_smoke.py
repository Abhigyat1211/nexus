"""Explicit integration test using two Uvicorn processes and real Memurai groups."""
import json
import socket
import subprocess
import sys
from contextlib import ExitStack
from unittest.mock import patch
from time import time
from time import monotonic, sleep
from uuid import uuid4

from django.conf import settings
from django.test import TransactionTestCase
from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from chat.models import ChatMessage
from chat.limits import issue
from events.outbox import dispatch_batch, consume
from workspaces.services import add_member, remove_member
from .test_tasks import Scenario
from .test_workspaces import client_for

ORIGIN = "http://localhost:5173"
TICKET = "/api/v1/realtime/ticket/"


def stop(process):
    if process.poll() is None:
        process.terminate()
    process.wait(timeout=10)


def receive(ws):
    return json.loads(ws.recv(timeout=7))


def send(ws, kind, **fields):
    ws.send(json.dumps({"type": kind, **fields}))


class LiveSmoke(Scenario, TransactionTestCase):
    def server(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        proc = subprocess.Popen([sys.executable, "-m", "tests.live_server", settings.WS_PREFIX, str(port)],
                                cwd=settings.BASE_DIR, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(stop, proc)
        until = monotonic() + 35
        while monotonic() < until and proc.poll() is None:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.4):
                    return f"ws://127.0.0.1:{port}/ws/v1/realtime/"
            except OSError:
                sleep(0.15)
        self.fail("ASGI process did not start")

    def ticket(self, client):
        response = client.post(TICKET)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response["Cache-Control"], "no-store")
        return response.json()["ticket"]

    def test_auth_and_frame_bounds(self):
        url = self.server()
        with connect(url, origin=ORIGIN, proxy=None) as ws:
            with self.assertRaises(ConnectionClosed) as closed:
                ws.recv(timeout=8)
            self.assertIsNotNone(closed.exception.rcvd, str(closed.exception))
            self.assertEqual(closed.exception.rcvd.code, 4401)
        with connect(url, origin=ORIGIN, proxy=None) as ws:
            token = issue(self.cara.pk, int(time()) + 3, "127.0.0.1")["ticket"]
            send(ws, "auth", ticket=token)
            self.assertEqual(receive(ws)["type"], "auth.ok")
            with self.assertRaises(ConnectionClosed) as closed:
                ws.recv(timeout=6)
            self.assertIsNotNone(closed.exception.rcvd, str(closed.exception))
            self.assertEqual(closed.exception.rcvd.code, 4401)
        with ExitStack() as stack:
            for index in range(4):
                ws = stack.enter_context(connect(url, origin=ORIGIN, proxy=None))
                send(ws, "auth", ticket=self.ticket(self.worker))
                result = receive(ws)
                if index < 3:
                    self.assertEqual(result["type"], "auth.ok")
                else:
                    self.assertEqual(result["code"], "rate_limited")
        with connect(url, origin=ORIGIN, proxy=None) as ws:
            ws.send("x" * 17000)
            with self.assertRaises(ConnectionClosed) as closed:
                ws.recv(timeout=6)
            self.assertIsNotNone(closed.exception.rcvd, str(closed.exception))
            self.assertEqual(closed.exception.rcvd.code, 1009)

    def test_missed_revoke_still_denies_live_data(self):
        url = self.server()
        other = add_member(self.alice, self.ws.pk, username="dan")
        group = dict(workspace_id=self.ws.pk, channel_id=self.ws.channels.get().pk)
        with connect(url, origin=ORIGIN, proxy=None) as ws:
            send(ws, "auth", ticket=self.ticket(client_for(self.dan)))
            self.assertEqual(receive(ws)["type"], "auth.ok")
            send(ws, "chat.subscribe", request_id="join", **group)
            self.assertEqual(receive(ws)["type"], "chat.subscribed")
            with patch("chat.live.publish"):
                remove_member(self.alice, self.ws.pk, other.pk)
            send(ws, "chat.send", request_id="lost", body="revoked", client_message_id=str(uuid4()), **group)
            self.assertEqual(receive(ws)["code"], "not_found")
            path = self.root + f'channels/{group["channel_id"]}/messages/'
            data = {"body": "after removal", "client_message_id": str(uuid4())}
            self.assertEqual(self.worker.post(path, data, format="json").status_code, 201)
            with self.assertRaises(ConnectionClosed) as closed:
                ws.recv(timeout=6)
            self.assertIsNotNone(closed.exception.rcvd, str(closed.exception))
            self.assertEqual(closed.exception.rcvd.code, 4403)

    def test_cross_process(self):
        a, b = self.server(), self.server()
        other = add_member(self.alice, self.ws.pk, username="dan")
        dispatch_batch(consume)
        guest = client_for(self.dan)
        group = dict(workspace_id=self.ws.pk, channel_id=self.ws.channels.get().pk)
        with self.assertRaises(InvalidStatus):
            connect(a, origin="http://untrusted.invalid", proxy=None)
        with connect(a, origin=ORIGIN, proxy=None) as left, connect(b, origin=ORIGIN, proxy=None) as right:
            token = self.ticket(self.worker)
            for ws, ticket in ((left, token), (right, self.ticket(guest))):
                send(ws, "auth", ticket=ticket)
                self.assertEqual(receive(ws)["type"], "auth.ok")
                send(ws, "chat.subscribe", request_id="join", **group)
                self.assertEqual(receive(ws)["high_water_sequence"], 0)
            sleep(6)  # Cross a complete idle Redis blocking-pop interval.
            send(left, "ping", request_id="alive")
            self.assertEqual(receive(left), {"type": "pong", "request_id": "alive"})
            with connect(b, origin=ORIGIN, proxy=None) as replay:
                send(replay, "auth", ticket=token)
                self.assertEqual(receive(replay)["type"], "auth.error")
            data = dict(body="Hello", client_message_id=str(uuid4()), mentioned_user_ids=[self.dan.pk],
                        task_ref_id=self.ws.tasks.get().pk)
            send(left, "chat.send", request_id="msg", **group, **data)
            ack = receive(left)
            self.assertEqual(ack["type"], "chat.ack", ack)
            self.assertEqual(ack["message"]["task_ref"]["id"], data["task_ref_id"])
            event = receive(right)
            self.assertEqual(event["type"], "chat.message")
            self.assertTrue(event["message"]["task_ref_unavailable"])
            self.assertIsNone(event["message"]["task_ref"])
            self.assertNotIn("client_message_id", event["message"])
            url = self.root + f'channels/{group["channel_id"]}/messages/'
            retry = self.worker.post(url, data, format="json")
            self.assertEqual(retry.status_code, 200)
            self.assertEqual(ChatMessage.objects.count(), 1)
            dispatch_batch(consume)
            self.assertEqual(receive(right)["type"], "notification.created")
            remove_member(self.alice, self.ws.pk, other.pk)
            self.assertEqual(receive(right)["type"], "workspace.access_changed")
            with self.assertRaises(ConnectionClosed) as closed:
                right.recv(timeout=7)
            self.assertIsNotNone(closed.exception.rcvd, str(closed.exception))
            self.assertEqual(closed.exception.rcvd.code, 4403)
