from django.db.models import Count, Exists, Q

from tasks.dependencies import unmet

from tasks.dates import business_today, overdue_condition
from tasks.models import Status
from tasks.selectors import participating, visible_tasks
from workspaces.models import Role
from workspaces.selectors import current_membership
from .cache import cached_metrics, metric_key


def aggregate_metrics(rows, today, user_id=None):
    # Combine owner, collaborator and union counts in one personal aggregate.
    groups = {"summary": Q()} if user_id is None else {
        "assigned_to_me": Q(assigned_to_id=user_id),
        "collaborating_on": ~Q(assigned_to_id=user_id),
        "participating_in": Q(),
    }
    conditions = {
        "total": Q(), "pending": ~Q(status=Status.APPROVED),
        "completed": Q(status=Status.APPROVED), "overdue": overdue_condition(today),
        "blocked": Q(status=Status.TODO) & Q(Exists(unmet())),
        "awaiting_approval": Q(status=Status.SUBMITTED),
    }
    counts = rows.aggregate(**{
        group + key: Count("pk", filter=(scope & condition) or None)
        for group, scope in groups.items() for key, condition in conditions.items()
    })
    result = {}
    for group in groups:
        metrics = {key: counts[group + key] for key in conditions}
        total = metrics["total"]
        metrics["completion_rate"] = round(100 * metrics["completed"] / total, 1) if total else 0
        result[group] = metrics
    return result if user_id else result["summary"]


def dashboard(actor, workspace_id):
    membership = current_membership(actor, workspace_id)
    rows = visible_tasks(membership)
    today = business_today()
    personal = cached_metrics(
        metric_key(workspace_id, today, actor.pk),
        lambda: aggregate_metrics(rows.filter(participating(actor.pk)), today, actor.pk),
    )
    admin = membership.role == Role.ADMIN
    summary = cached_metrics(
        metric_key(workspace_id, today), lambda: aggregate_metrics(rows, today)
    ) if admin else personal["participating_in"]
    return {"scope": "WORKSPACE" if admin else "PERSONAL", "as_of_date": today, "summary": summary, **personal}
