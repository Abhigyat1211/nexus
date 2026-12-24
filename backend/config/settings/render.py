"""Only the free Render Blueprint uses private internal Key Value addresses."""
import os
import re
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "")
frontend = os.environ.get("VERCEL_HOST", "")
address = os.environ.get("INTERNAL_REDIS_URL", "")
redis = urlsplit(address)
if (not re.fullmatch(r"[a-z0-9-]+\.onrender\.com", host)
        or not re.fullmatch(r"[a-z0-9-]+\.vercel\.app", frontend)
        or redis.scheme != "redis" or not re.fullmatch(r"red-[a-z0-9-]+", redis.hostname or "")
        or redis.port != 6379 or redis.path not in ("", "/", "/0") or redis.query or redis.fragment):
    raise ImproperlyConfigured("Check the Render private service and exact frontend/backend hostnames.")
if os.environ.get("PRIVATE_FILE_ROOT"):
    raise ImproperlyConfigured("Free Render disks cannot store private attachments.")

# Never accept public plaintext Redis URLs. The Blueprint supplies a private service name.
for key, db in (("REDIS_URL", 0), ("CELERY_BROKER_URL", 2), ("WS_REDIS_URL", 4)):
    os.environ[key] = f"redis://{redis.netloc}/{db}"
os.environ["DJANGO_ALLOWED_HOSTS"] = host + "," + frontend
os.environ["WS_ORIGINS"] = "https://" + frontend

from .prod import *

CSRF_TRUSTED_ORIGINS = list(WS_ORIGINS)
DATABASES["default"]["OPTIONS"].update(connect_timeout=12, sslrootcert="system")
