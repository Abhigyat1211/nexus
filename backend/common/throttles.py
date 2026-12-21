from redis.exceptions import RedisError
from rest_framework.exceptions import APIException
from rest_framework.throttling import ScopedRateThrottle, UserRateThrottle


class QuotaUnavailable(APIException):
    status_code = 503
    default_code = "quota_unavailable"
    default_detail = "Rate limiting is temporarily unavailable."


class RequireCache:
    def allow_request(self, request, view):
        # Missing quota data cannot safely be treated as an unused quota.
        try:
            return super().allow_request(request, view)
        except (RedisError, OSError) as exc:
            raise QuotaUnavailable() from exc


class ScopedThrottle(RequireCache, ScopedRateThrottle):
    """Per-scope quotas by user for workflows or by IP for public auth."""


class GeneralThrottle(RequireCache, UserRateThrottle):
    """One shared per-user quota across protected endpoints."""
