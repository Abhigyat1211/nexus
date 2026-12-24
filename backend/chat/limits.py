"""Shared REST and WebSocket limits. Every check and mutation is one Redis operation."""
import hashlib
import json
import secrets
from datetime import datetime, timezone
from functools import lru_cache
from time import time

from django.conf import settings
from redis import Redis
from redis.exceptions import RedisError
from rest_framework.exceptions import Throttled

from common.throttles import QuotaUnavailable


@lru_cache(maxsize=4)
def client(url):
    return Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)


def redis_call(method, *args, **kwargs):
    try:
        return getattr(client(settings.WS_REDIS_URL), method)(*args, **kwargs)
    except (RedisError, OSError) as exc:
        raise QuotaUnavailable() from exc


def key(name):
    return f"{settings.WS_PREFIX}:{name}"


# A rolling window avoids bursts at the boundary between two fixed windows.
WINDOW = """
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[2]) then return 0 end
redis.call('ZADD', KEYS[1], now + tonumber(ARGV[3]), ARGV[4])
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]) + 1)
return 1
"""


def limit(name, maximum, seconds, member=None):
    member = member or secrets.token_hex(16)
    if not redis_call("eval", WINDOW, 1, key(name), time(), maximum, seconds, member):
        raise Throttled(wait=seconds)


def release(name, member):
    redis_call("zrem", key(name), member)


def ticket_key(ticket):
    return key("ticket:" + hashlib.sha256(ticket.encode()).hexdigest())


def issue(uid, expiry, ip):
    limit(f"ticket:ip:{ip}", 60, 60)
    limit(f"ticket:user:{uid}", 15, 60)
    ticket = secrets.token_urlsafe(32)
    until = min(int(time()) + 30, expiry)
    if not redis_call("set", ticket_key(ticket), json.dumps([uid, expiry, until]), ex=max(1, until - int(time())), nx=True):
        raise QuotaUnavailable()
    return {"ticket": ticket, "expires_at": datetime.fromtimestamp(until, timezone.utc)}


def consume(ticket):
    # Lua GET + DEL is atomic even on Memurai versions without GETDEL.
    raw = redis_call("eval", "local v=redis.call('GET',KEYS[1]); redis.call('DEL',KEYS[1]); return v",
                     1, ticket_key(ticket))
    if raw:
        uid, expiry, until = json.loads(raw)
        if time() < min(expiry, until):
            return uid, expiry
