from tasks.selectors import visible_tasks
from workspaces.models import Role
from workspaces.selectors import current_membership
from .models import ActivityLog


def visible_activity(actor, workspace_id):
    membership = current_membership(actor, workspace_id)
    rows = ActivityLog.objects.filter(workspace_id=workspace_id)
    # Admins retain deletion history. Members see only currently assigned live tasks.
    if membership.role != Role.ADMIN:
        rows = rows.filter(task_id__in=visible_tasks(membership).values("pk"))
    return rows.select_related("actor").order_by("-created_at", "-id")
