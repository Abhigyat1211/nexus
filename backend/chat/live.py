import asyncio
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.dispatch import receiver

from events.outbox import notification_created


async def broadcast(group, event):
    await asyncio.wait_for(get_channel_layer().group_send(group, event), timeout=2)


def publish(group, **event):
    # Group delivery is only a hint. PostgreSQL history recovers missed broadcasts.
    try:
        async_to_sync(broadcast)(group, event)
    except Exception:
        logging.getLogger(__name__).warning("Live hint unavailable for %s", event["type"])


def access_changed(workspace_id, uid):
    transaction.on_commit(lambda: publish(f"user.{uid}", type="workspace.access_changed", workspace_id=workspace_id))


@receiver(notification_created)
def notify(sender, recipient_id, notification_id, **kwargs):
    publish(f"user.{recipient_id}", type="notification.created", notification_id=notification_id)


def message_created(workspace_id, channel_id, message_id):
    transaction.on_commit(lambda: publish(f"chat.{channel_id}", type="chat.message", workspace_id=workspace_id,
                                          channel_id=channel_id, message_id=message_id))
