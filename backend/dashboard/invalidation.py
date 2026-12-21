from django.db import transaction
from django.dispatch import Signal, receiver

from tasks.dates import business_today
from .cache import delete_metrics, metric_key

dashboard_invalidated = Signal()


@receiver(dashboard_invalidated)
def invalidate_metrics(sender, workspace_id, user_ids, mutation_date, **kwargs):
    days = {mutation_date, business_today()}
    keys = [metric_key(workspace_id, day, uid) for day in days for uid in (None, *user_ids)]
    delete_metrics(keys)


def invalidate_after_commit(workspace_id, *user_ids):
    # Capture both sides of a reassignment and the date before a possible midnight commit.
    affected = frozenset(user_ids)
    mutation_date = business_today()
    transaction.on_commit(lambda: dashboard_invalidated.send_robust(
        sender=invalidate_after_commit, workspace_id=workspace_id,
        user_ids=affected, mutation_date=mutation_date,
    ))
