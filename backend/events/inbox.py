from django.db.models import Exists, F, OuterRef, Q

from tasks.models import TaskCollaborator
from workspaces.models import Role, WorkspaceMembership
from .models import Category, Notification, NotificationPreference


def visible(user, workspace_id=None, unread=None, type=None):
    # Use the same SQL scope for listing, counting and marking read.
    membership = WorkspaceMembership.objects.filter(workspace_id=OuterRef("workspace_id"), user=user,
                                                      user__is_active=True)
    collaborator = TaskCollaborator.objects.filter(task_id=OuterRef("task_id"), user=user)
    access = Q(Exists(membership.filter(role=Role.ADMIN))) | Q(task__assigned_to=user) | Q(Exists(collaborator))
    rows = Notification.objects.filter(Exists(membership), recipient=user).filter(
        Q(target_type="WORKSPACE") | Q(target_type="CHANNEL", channel__workspace_id=F("workspace_id")) |
        (access & Q(task__workspace_id=F("workspace_id"), task__deleted_at=None, comment__deleted_at=None))
    )
    if workspace_id:
        rows = rows.filter(workspace_id=workspace_id)
    if unread is not None:
        rows = rows.filter(read_at__isnull=unread)
    if type:
        rows = rows.filter(notification_type=type)
    return rows.select_related("workspace", "task", "event", "channel")


def preferences(user):
    return {**dict.fromkeys(Category.values, True),
            **dict(NotificationPreference.objects.filter(user=user).values_list("category", "enabled"))}
