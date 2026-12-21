from django.db.models import Count, Q

from tasks.dates import business_today, overdue_condition
from tasks.models import Status
from tasks.selectors import visible_tasks
from workspaces.models import Role
from workspaces.selectors import current_membership
from .cache import cached_metrics, metric_key


def aggregate_metrics(rows, today):
    # PostgreSQL counts all subsets in a single scan per requested scope.
    counts = rows.aggregate(
        total=Count("pk"),
        pending=Count("pk", filter=Q(status__in=[Status.TODO, Status.IN_PROGRESS, Status.SUBMITTED])),
        completed=Count("pk", filter=Q(status=Status.APPROVED)),
        overdue=Count("pk", filter=overdue_condition(today)),
        awaiting_approval=Count("pk", filter=Q(status=Status.SUBMITTED)),
    )
    total = counts["total"]
    counts["completion_rate"] = round(100 * counts["completed"] / total, 1) if total else 0
    return counts


def dashboard(actor, workspace_id):
    # Always authorize against PostgreSQL, including on Redis hits.
    membership = current_membership(actor, workspace_id)
    rows = visible_tasks(membership)
    today = business_today()
    personal = cached_metrics(
        metric_key(workspace_id, today, actor.pk),
        lambda: aggregate_metrics(rows.filter(assigned_to=actor), today),
    )
    admin = membership.role == Role.ADMIN
    summary = cached_metrics(
        metric_key(workspace_id, today), lambda: aggregate_metrics(rows, today)
    ) if admin else personal
    return {
        "scope": "WORKSPACE" if admin else "PERSONAL",
        "as_of_date": today,
        "summary": summary,
        "assigned_to_me": personal,
    }
