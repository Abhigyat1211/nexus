from uuid import uuid4

from django.conf import settings
from django.db import models
from django.utils.timezone import now


class EventType(models.TextChoices):
    TASK_ASSIGNED = "TASK_ASSIGNED"
    OWNER_CHANGED = "OWNER_CHANGED"
    COLLABORATOR_ADDED = "COLLABORATOR_ADDED"
    TASK_SUBMITTED = "TASK_SUBMITTED"
    TASK_UNBLOCKED = "TASK_UNBLOCKED"
    TASK_APPROVED = "TASK_APPROVED"
    TASK_REJECTED = "TASK_REJECTED"
    MEMBER_ADDED = "MEMBER_ADDED"
    DEADLINE_APPROACHING = "DEADLINE_APPROACHING"
    TASK_OVERDUE = "TASK_OVERDUE"
    CHAT_MENTIONED = "CHAT_MENTIONED"
    COMMENT_MENTIONED = "COMMENT_MENTIONED"


class OutboxEvent(models.Model):
    # Commit a durable fact alongside domain writes. Workers will claim it later.
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.PROTECT, db_index=False)
    event_key = models.CharField(max_length=255, unique=True)
    event_type = models.CharField(max_length=32, choices=EventType.choices)
    schema_version = models.PositiveIntegerField(default=1)
    aggregate_type = models.CharField(max_length=32)
    aggregate_id = models.CharField(max_length=64)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=8, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    available_at = models.DateTimeField(default=now)
    lease_token = models.UUIDField(null=True)
    lease_expires_at = models.DateTimeField(null=True)
    processed_at = models.DateTimeField(null=True)
    last_error_code = models.CharField(max_length=64, null=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "available_at", "created_at"], name="event_dispatch"),
            models.Index(fields=["status", "lease_expires_at"], name="event_recovery"),
            models.Index(fields=["workspace", "created_at"], name="event_workspace"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(event_type__in=EventType.values, schema_version__gte=1),
                                   name="event_valid_type"),
            models.CheckConstraint(name="event_state_consistent", condition=(
                (models.Q(status="LEASED", lease_token__isnull=False, lease_expires_at__isnull=False)
                 | models.Q(status__in=["PENDING", "DONE", "DEAD"], lease_token=None, lease_expires_at=None))
                & (models.Q(status="DONE", processed_at__isnull=False)
                   | (~models.Q(status="DONE") & models.Q(processed_at=None)))
            )),
        ]


class Category(models.TextChoices):
    MENTIONS = "MENTIONS"
    DEADLINE_REMINDERS = "DEADLINE_REMINDERS"
    OVERDUE_REMINDERS = "OVERDUE_REMINDERS"


class NotificationPreference(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, db_index=False)
    category = models.CharField(max_length=24, choices=Category.choices)
    enabled = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "category"], name="pref_per_user"),
            models.CheckConstraint(condition=models.Q(category__in=Category.values), name="pref_category_valid"),
        ]


class Notification(models.Model):
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.PROTECT)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, db_index=False)
    event = models.ForeignKey(OutboxEvent, on_delete=models.PROTECT, db_index=False)
    notification_type = models.CharField(max_length=32, choices=EventType.choices)
    target_type = models.CharField(max_length=16)
    target_id = models.CharField(max_length=64)
    # Explicit relations let every feed/count query enforce current visibility in SQL.
    task = models.ForeignKey("tasks.Task", null=True, on_delete=models.PROTECT)
    channel = models.ForeignKey("chat.ChatChannel", null=True, on_delete=models.PROTECT)
    comment = models.ForeignKey("comments.TaskComment", null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "recipient", "notification_type"], name="one_event_alert"),
            models.CheckConstraint(condition=models.Q(notification_type__in=EventType.values), name="alert_type_valid"),
            models.CheckConstraint(name="alert_target_valid", condition=(
                models.Q(target_type="CHANNEL", task=None, comment=None, channel__isnull=False)
                | models.Q(target_type="WORKSPACE", task=None, comment=None, channel=None)
                | models.Q(target_type="TASK", channel=None, task__isnull=False, comment=None)
                | models.Q(target_type="COMMENT", channel=None, task__isnull=False, comment__isnull=False)
            )),
        ]
        indexes = [
            models.Index(fields=["recipient", "-created_at", "-id"], name="inbox_recent"),
            models.Index(fields=["recipient", "workspace", "-created_at", "-id"],
                         condition=models.Q(read_at=None), name="inbox_unread"),
        ]
