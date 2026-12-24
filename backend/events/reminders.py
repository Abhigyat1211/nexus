from datetime import timedelta

from django.db import transaction

from tasks.dates import business_today
from tasks.models import Status, Task
from workspaces.models import Role, Workspace
from .models import EventType, OutboxEvent


def window(deadline, today):
    return {1: "tomorrow", 0: "today"}.get((deadline - today).days, "overdue" if deadline < today else None)


@transaction.atomic
def schedule_one(workspace_id, task_id):
    workspace = Workspace.objects.select_for_update().get(pk=workspace_id)
    task = workspace.tasks.select_for_update().filter(pk=task_id, deleted_at=None).exclude(status=Status.APPROVED).first()
    if not task:
        return 0
    period = window(task.deadline, business_today())
    if not period:
        return 0
    members = workspace.memberships.filter(user__is_active=True)
    participants = {task.assigned_to_id, *task.collaborators.values_list("user_id", flat=True)}
    kind = EventType.DEADLINE_APPROACHING
    if period == "overdue":
        kind = EventType.TASK_OVERDUE
        participants.update(members.filter(role=Role.ADMIN).values_list("user_id", flat=True))
    deadline = task.deadline.isoformat()
    # A date change creates a new identity. Returning to an old date cannot repeat it.
    keys = {f"deadline:{task.pk}:{uid}:{deadline}:{period}": uid
            for uid in members.filter(user_id__in=participants).values_list("user_id", flat=True)}
    existing = set(OutboxEvent.objects.filter(event_key__in=keys).values_list("event_key", flat=True))
    rows = [OutboxEvent(workspace=workspace, event_type=kind, aggregate_type="TASK", aggregate_id=str(task.pk),
                        event_key=key, payload={"candidate_ids": [uid], "period": period, "deadline": deadline})
            for key, uid in keys.items() if key not in existing]
    OutboxEvent.objects.bulk_create(rows)
    return len(rows)


def scan():
    tomorrow = business_today() + timedelta(days=1)
    rows = Task.objects.filter(deleted_at=None, deadline__lte=tomorrow).exclude(status=Status.APPROVED)
    last = total = 0
    while batch := list(rows.filter(pk__gt=last).order_by("pk").values_list("workspace_id", "pk")[:100]):
        for workspace_id, last in batch:
            total += schedule_one(workspace_id, last)
    return total
