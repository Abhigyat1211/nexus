import os
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured


def check_local_storage(db, cache_url, name, redis_db):
    """Fail closed before a destructive test run or a local demonstration seed."""
    loopback = {"localhost", "127.0.0.1", "::1"}
    if (db["HOST"] not in loopback or db["NAME"] != name or db["USER"] != "nexus"
            or str(db["PORT"]) != "5432" or os.getenv("PGSERVICE")
            or os.getenv("PGHOSTADDR") not in (None, "127.0.0.1", "::1")):
        raise ImproperlyConfigured(f"Expected local PostgreSQL database {name} on port 5432.")
    # A query string can override the Redis DB selected by the URL path.
    url = urlsplit(cache_url)
    if (url.scheme != "redis" or url.hostname not in loopback or url.port != 6379
            or url.path != f"/{redis_db}" or url.query or url.fragment):
        raise ImproperlyConfigured(f"Expected local Memurai database {redis_db} on port 6379.")
