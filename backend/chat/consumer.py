import asyncio
import json
from contextlib import suppress
from datetime import datetime, timezone
from time import time
from uuid import uuid4

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.http import Http404
from rest_framework.exceptions import APIException, Throttled

from accounts.models import User
from events.inbox import visible
from . import limits, services

rate = sync_to_async(limits.limit, thread_sensitive=False)
release = sync_to_async(limits.release, thread_sensitive=False)


def identifier(value):
    return type(value) is int and 0 < value < 2**63


@database_sync_to_async
def high_water(user, workspace_id, channel_id):
    return services.channels(user, workspace_id).values_list("last_sequence", flat=True).filter(pk=channel_id).first()


@database_sync_to_async
def alert_workspace(user, pk):
    return visible(user).filter(pk=pk).values_list("workspace_id", flat=True).first()


class Realtime(AsyncWebsocketConsumer):
    user = None
    subscription = None
    lease = None
    closing = False
    timer = None

    async def connect(self):
        origins = [v for k, v in self.scope["headers"] if k == b"origin"]
        if (len(origins) != 1 or origins[0].decode("latin1") not in settings.WS_ORIGINS
                or self.scope.get("query_string")):
            return await self.stop(4403)
        ip = (self.scope.get("client") or ("unknown",))[0]
        self.slot = uuid4().hex
        try:
            await rate(f"connect:{ip}", 60, 60)
            await rate(f"unauth:{ip}", 10, 6, self.slot)
            self.lease = f"unauth:{ip}"
        except APIException as exc:
            return await self.stop(4429 if isinstance(exc, Throttled) else 1011)
        await self.accept()
        self.authenticated = asyncio.Event()
        self.timer = asyncio.create_task(self.watch())

    async def watch(self):
        try:
            try:
                await asyncio.wait_for(self.authenticated.wait(), timeout=5)
            except asyncio.TimeoutError:
                return await self.stop(4401)
            while not self.closing:
                await asyncio.sleep(max(0, min(30, self.expiry - time())))
                if not await self.active():
                    return
                if self.subscription:
                    await high_water(self.user, *self.subscription)
        except Http404:
            await self.stop(4403)
        except Exception:
            await self.stop(1011)

    async def active(self):
        if self.closing:
            return False
        if time() >= self.expiry or not await database_sync_to_async(
                User.objects.filter(pk=self.user.pk, is_active=True).exists)():
            await self.stop(4401)
            return False
        return True

    async def stop(self, code):
        if not self.closing:
            self.closing = True
            await self.close(code)

    async def disconnect(self, code):
        self.closing = True
        if self.timer:
            self.timer.cancel()
            with suppress(asyncio.CancelledError):
                await self.timer
        if self.lease:
            with suppress(APIException):
                await release(self.lease, self.slot)
        if self.user:
            await self.channel_layer.group_discard(f"user.{self.user.pk}", self.channel_name)
        await self.unsubscribe()

    async def reply(self, kind, **fields):
        if self.closing:
            return
        if self.user and time() >= self.expiry:
            return await self.stop(4401)
        try:
            await asyncio.wait_for(self.send(text_data=json.dumps({"type": kind, **fields})), timeout=5)
        except asyncio.TimeoutError:
            await self.stop(1011)

    async def authenticate(self, frame):
        ticket = frame.get("ticket")
        if set(frame) != {"type", "ticket"} or frame["type"] != "auth" or not isinstance(ticket, str):
            return await self.auth_error()
        credentials = await sync_to_async(limits.consume, thread_sensitive=False)(ticket)
        if not credentials or self.closing:
            return await self.auth_error()
        uid, expiry = credentials
        user = await database_sync_to_async(User.objects.filter(pk=uid, is_active=True).first)()
        if not user or expiry <= time() or self.closing:
            return await self.auth_error()
        self.expiry = min(expiry, int(time()) + 600)
        name = f"open:{uid}"
        await rate(name, 3, max(1, self.expiry - int(time()) + 1), self.slot)
        previous, self.lease = self.lease, name
        await release(previous, self.slot)
        self.user = user
        self.authenticated.set()
        await self.channel_layer.group_add(f"user.{uid}", self.channel_name)
        await self.reply("auth.ok", user_id=uid, expires_at=datetime.fromtimestamp(self.expiry, timezone.utc).isoformat())

    async def auth_error(self):
        await self.reply("auth.error", code="invalid_ticket")
        await self.stop(4401)

    async def unsubscribe(self):
        if self.subscription:
            _, cid = self.subscription
            self.subscription = None
            await self.channel_layer.group_discard(f"chat.{cid}", self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if self.closing:
            return
        if text_data is None:
            return await self.stop(1008)
        if len(text_data.encode()) > 16384:
            return await self.stop(1009)
        request_id = None
        try:
            frame = json.loads(text_data)
            if not isinstance(frame, dict):
                raise ValueError()
            if not self.user:
                return await self.authenticate(frame)
            if not await self.active():
                return
            request_id = frame.pop("request_id", None)
            if not isinstance(request_id, str) or not 1 <= len(request_id) <= 100:
                request_id = None
                raise ValueError()
            await self.handle_frame(request_id, frame)
        except Throttled as exc:
            await self.reply("error", request_id=request_id, code="rate_limited", detail="Retry later.", retry_after=exc.wait)
            if not self.user:
                await self.stop(4429)
        except Http404:
            await self.reply("error", request_id=request_id, code="not_found", detail="Channel or resource unavailable.")
        except APIException as exc:
            code = getattr(exc.detail, "code", "invalid_input")
            await self.reply("error", request_id=request_id, code=code, detail="Request refused.")
            if not self.user or exc.status_code == 503:
                await self.stop(1011)
        except (ValueError, RecursionError):
            if not self.user:
                return await self.auth_error()
            await self.reply("error", request_id=request_id, code="invalid_frame", detail="Invalid request.")
        except Exception:
            await self.stop(1011)

    async def handle_frame(self, rid, frame):
        kind = frame.pop("type", None)
        if kind == "ping" and not frame:
            return await self.reply("pong", request_id=rid)
        cid = frame.pop("channel_id", None)
        if not identifier(cid):
            raise ValueError()
        if kind == "chat.unsubscribe" and not frame:
            if self.subscription and self.subscription[1] == cid:
                await self.unsubscribe()
            return await self.reply("chat.unsubscribed", request_id=rid, channel_id=cid)
        wid = frame.pop("workspace_id", None)
        if not identifier(wid):
            raise ValueError()
        if kind == "chat.subscribe" and not frame:
            await self.unsubscribe()
            if await high_water(self.user, wid, cid) is None:
                raise Http404()
            await self.channel_layer.group_add(f"chat.{cid}", self.channel_name)
            self.subscription = (wid, cid)
            # Join before taking the final high-water mark so catch-up covers concurrent sends.
            water = await high_water(self.user, wid, cid)
            return await self.reply("chat.subscribed", request_id=rid, workspace_id=wid, channel_id=cid,
                                    high_water_sequence=water)
        if kind == "chat.send" and self.subscription == (wid, cid):
            row, _ = await database_sync_to_async(services.send)(self.user, wid, cid, frame)
            return await self.reply("chat.ack", request_id=rid, message=row)
        raise ValueError()

    async def chat_message(self, event):
        scope = (event["workspace_id"], event["channel_id"])
        if self.subscription != scope or not await self.active():
            return
        try:
            # Group membership is transient. Always check DB visibility again before forwarding.
            row = await database_sync_to_async(services.message)(self.user, *scope, event["message_id"])
        except Http404:
            return await self.stop(4403)
        await self.reply("chat.message", workspace_id=scope[0], channel_id=scope[1],
                         sequence=row["sequence"], message=row)

    async def notification_created(self, event):
        if self.user and await self.active():
            wid = await alert_workspace(self.user, event["notification_id"])
            if wid:
                await self.reply("notification.created", notification_id=event["notification_id"], workspace_id=wid)

    async def workspace_access_changed(self, event):
        if self.user and await self.active():
            wid = event["workspace_id"]
            await self.reply("workspace.access_changed", workspace_id=wid)
            if self.subscription and self.subscription[0] == wid:
                try:
                    await high_water(self.user, *self.subscription)
                except Http404:
                    await self.stop(4403)
