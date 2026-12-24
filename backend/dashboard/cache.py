import logging

from django.core.cache import caches

logger = logging.getLogger(__name__)
TTL = 60


def redis_key(key, key_prefix, version):
    # Keys already contain the application and schema version. Only tests add a namespace.
    return f"{key_prefix}:{key}" if key_prefix else key


def metric_key(workspace_id, day, user_id=None):
    scope = "all" if user_id is None else f"u:{user_id}"
    version = "v3"  # Earlier bundles lack the blocked metric.
    return f"nexus:{version}:dashboard:w:{workspace_id}:{scope}:{day.isoformat()}"


def cached_metrics(key, compute):
    # Keep database exceptions outside the cache-only failure boundary.
    try:
        metrics = caches["dashboard"].get(key)
    except Exception as exc:
        logger.warning("Dashboard cache read failed (%s)", type(exc).__name__)
        return compute()
    if metrics is None:
        metrics = compute()
        try:
            caches["dashboard"].set(key, metrics, timeout=TTL)
        except Exception as exc:
            logger.warning("Dashboard cache write failed (%s)", type(exc).__name__)
    return metrics


def delete_metrics(keys):
    try:
        caches["dashboard"].delete_many(keys)
    except Exception as exc:
        logger.warning("Dashboard cache deletion failed (%s)", type(exc).__name__)
