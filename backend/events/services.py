from django.db import connection
from .models import OutboxEvent


def emit(event_type, workspace, actor, kind, pk, candidates, *, mutation, **ids):
    if not connection.in_atomic_block:
        raise RuntimeError("Outbox writes require an active domain transaction.")
    # Stable mutation IDs allow retries. Delivery must still recheck current permissions.
    return OutboxEvent.objects.create(
        workspace=workspace, event_type=event_type, event_key=f"{event_type}:{kind}:{pk}:{mutation}",
        aggregate_type=kind, aggregate_id=str(pk),
        payload={"actor_id": actor.pk, "candidate_ids": sorted(set(candidates)), **ids},
    )
