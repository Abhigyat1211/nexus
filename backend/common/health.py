from uuid import uuid4

from django.core.cache import cache
from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET
from redis.exceptions import RedisError


@require_GET
def health(request):
    # Exercise both dependencies without disclosing connection errors.
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            postgres = cursor.fetchone() == (1,)
    except DatabaseError:
        postgres = False

    key = f"health:{uuid4()}"
    try:
        cache.set(key, "ok", timeout=5)
        redis = cache.get(key) == "ok"
    except RedisError:
        redis = False

    return JsonResponse({"postgres": postgres, "redis": redis},
                        status=200 if postgres and redis else 503)
