import logging
from datetime import timedelta
from uuid import UUID, uuid4

from django.db import transaction
from django.db.models import Q
from django.dispatch import Signal
from django.utils import timezone

from workspaces.models import Workspace
from .delivery import materialize
from .models import OutboxEvent

logger = logging.getLogger(__name__)
notification_created = Signal()
MAX_ATTEMPTS = 8
LEASE_SECONDS = 120


def finish(row, status, code=None):
    row.status = status
    row.last_error_code = code
    row.lease_token = row.lease_expires_at = None
    if status == "DONE":
        row.processed_at = timezone.now()
    elif status == "PENDING":
        row.available_at = timezone.now() + timedelta(seconds=min(900, 5 * 2 ** row.attempts))
    else:
        logger.error("Dead outbox event %s (%s)", row.pk, code)
    row.save()


@transaction.atomic
def claim():
    # Never hold this lock while publishing. A lost job is recoverable after lease expiry.
    now = timezone.now()
    due = Q(status="PENDING", available_at__lte=now) | Q(status="LEASED", lease_expires_at__lte=now)
    row = OutboxEvent.objects.select_for_update(skip_locked=True).filter(due).order_by("created_at", "pk").first()
    if row is None:
        return None
    if row.attempts >= MAX_ATTEMPTS:
        finish(row, "DEAD", "retry_exhausted")
        return ()
    row.status = "LEASED"
    row.lease_token = uuid4()
    row.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
    row.attempts += 1
    row.save()
    return str(row.pk), str(row.lease_token)


@transaction.atomic
def fail(pk, token, code):
    row = OutboxEvent.objects.select_for_update().filter(pk=pk, status="LEASED", lease_token=token).first()
    if row:
        finish(row, "DEAD" if row.attempts >= MAX_ATTEMPTS else "PENDING", code)


def dispatch_batch(publish, limit=50):
    sent = 0
    for _ in range(limit):
        lease = claim()
        if lease is None:
            break
        if not lease:
            continue
        try:
            publish(*lease)
        except Exception:
            fail(*lease, "publish_failed")
            logger.warning("Dispatch paused after broker failure for %s", lease[0])
            break
        sent += 1
    return sent


@transaction.atomic
def commit_delivery(pk, token):
    workspace_id = OutboxEvent.objects.filter(pk=pk).values_list("workspace_id", flat=True).first()
    if not workspace_id:
        return
    workspace = Workspace.objects.select_for_update().get(pk=workspace_id)
    row = OutboxEvent.objects.select_for_update().get(pk=pk, workspace=workspace)
    if row.status != "LEASED" or row.lease_token != UUID(str(token)) or row.lease_expires_at <= timezone.now():
        return
    # Notifications and DONE commit together. A duplicate job sees DONE and exits.
    alerts = materialize(workspace, row)
    finish(row, "DONE")
    for alert in alerts:
        transaction.on_commit(lambda alert=alert: notification_created.send_robust(
            sender=commit_delivery, recipient_id=alert.recipient_id, notification_id=alert.pk))


def consume(pk, token):
    try:
        commit_delivery(pk, token)
    except Exception:
        # The failed transaction must unwind before recording the retry.
        fail(pk, token, "processing_failed")
        raise
