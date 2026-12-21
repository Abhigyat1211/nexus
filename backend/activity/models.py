from django.conf import settings
from django.db import models


class Action(models.TextChoices):
    WORKSPACE_CREATED = "WORKSPACE_CREATED"
    WORKSPACE_UPDATED = "WORKSPACE_UPDATED"
    MEMBER_ADDED = "MEMBER_ADDED"
    MEMBER_ROLE_CHANGED = "MEMBER_ROLE_CHANGED"
    MEMBER_REMOVED = "MEMBER_REMOVED"
    TASK_CREATED = "TASK_CREATED"
    TASK_UPDATED = "TASK_UPDATED"
    TASK_ASSIGNED = "TASK_ASSIGNED"
    TASK_STARTED = "TASK_STARTED"
    TASK_SUBMITTED = "TASK_SUBMITTED"
    TASK_APPROVED = "TASK_APPROVED"
    TASK_REJECTED = "TASK_REJECTED"
    TASK_DELETED = "TASK_DELETED"


class ActivityLog(models.Model):
    task = models.ForeignKey("tasks.Task", on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="activity_logs", db_index=False)
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE,
                                  related_name="activity_logs", db_index=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=32, choices=Action.choices)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(action__in=Action.values), name="activity_action_valid"),
        ]
        indexes = [
            models.Index(fields=["task", "-created_at", "-id"], name="activity_task_recent"),
            models.Index(fields=["workspace", "-created_at", "-id"], name="activity_workspace_recent"),
        ]
