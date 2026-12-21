from django.shortcuts import get_object_or_404

from common.errors import Conflict
from workspaces.models import Role
from workspaces.selectors import current_membership
from .models import Decision, Status, Submission, Task


def visible_tasks(membership):
    # Reuse this scope for reads and locks. Only read paths join related users.
    rows = Task.objects.filter(workspace_id=membership.workspace_id, deleted_at=None)
    if membership.role != Role.ADMIN:
        rows = rows.filter(assigned_to_id=membership.user_id)
    return rows


def task_list(actor, workspace_id):
    membership = current_membership(actor, workspace_id)
    return task_rows(membership)


def task_rows(membership):
    return visible_tasks(membership).select_related("assigned_to", "created_by").order_by("-created_at", "-id")


def task_detail(actor, workspace_id, task_id):
    return get_object_or_404(task_list(actor, workspace_id), pk=task_id)


def attempts(task):
    return Submission.objects.filter(task=task).select_related("submitted_by", "reviewed_by").order_by(
        "-attempt_number", "-id"
    )


def check_membership_change(workspace, member, *, removing):
    """Caller holds the workspace lock. Lock affected tasks before any attempt."""
    tasks = workspace.tasks.filter(deleted_at=None)
    assigned = tasks.filter(assigned_to_id=member.user_id).exclude(status=Status.APPROVED)
    if removing and assigned.select_for_update().order_by("pk").first():
        raise Conflict("Resolve or reassign active tasks first.", "active_assignments")

    # With two remaining active admins, every author has another reviewer.
    remaining = workspace.memberships.filter(role=Role.ADMIN, user__is_active=True).exclude(pk=member.pk)
    admins = list(remaining.values_list("user_id", flat=True)[:2])
    if len(admins) == 1:
        pending = tasks.filter(status=Status.SUBMITTED, assigned_to_id=admins[0])
        task = pending.select_for_update().order_by("pk").first()
        if task and task.submissions.select_for_update().filter(
            decision=Decision.PENDING, submitted_by_id=admins[0]
        ).order_by("pk").first():
            raise Conflict("A pending submission needs another active admin.", "orphan_review")
