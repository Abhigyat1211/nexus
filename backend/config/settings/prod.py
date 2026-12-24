from urllib.parse import urlsplit

from .base import *

DEBUG = False
_RENDER = os.environ.get("DJANGO_SETTINGS_MODULE") == "config.settings.render"
ALLOWED_HOSTS = [host.strip().lower() for host in required("DJANGO_ALLOWED_HOSTS").split(",")]
if any(not host or host.startswith(".") or any(c in host for c in "*/:@ ") for host in ALLOWED_HOSTS):
    raise ImproperlyConfigured("List explicit production DNS names.")
# The browser, SPA, API and WebSocket share one HTTPS origin per host.
if not WS_ORIGINS or not set(WS_ORIGINS) <= {"https://" + host for host in ALLOWED_HOSTS}:
    raise ImproperlyConfigured("Set WS_ORIGINS to approved https://host origins.")
if any(len(key) < 50 or len(set(key)) < 5 or key.startswith("django-insecure-")
       for key in (SECRET_KEY, SIMPLE_JWT["SIGNING_KEY"])):
    raise ImproperlyConfigured("Generate two independent random production keys (50+ characters).")

SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 3600
STATIC_ROOT = BASE_DIR / "staticfiles"
DATABASES["default"]["PASSWORD"] = required("PGPASSWORD")
DATABASES["default"]["OPTIONS"]["sslmode"] = "verify-full"
if os.getenv("PGSSLROOTCERT"):
    DATABASES["default"]["OPTIONS"]["sslrootcert"] = required("PGSSLROOTCERT")

# Redis transports must be explicit so jobs cannot silently fall back to AMQP.
CELERY_BROKER_URL = required("CELERY_BROKER_URL")
redis_urls = [required(key) for key in ("REDIS_URL", "CELERY_BROKER_URL", "WS_REDIS_URL")]
targets = set()
for address in redis_urls:
    url = urlsplit(address)
    db = url.path.removeprefix("/") or "0"
    if url.scheme != ("redis" if _RENDER else "rediss") or not url.hostname or not db.isdecimal() or url.query or url.fragment:
        raise ImproperlyConfigured("Use rediss://host:port/db without query overrides.")
    targets.add((url.hostname, url.port or 6379, int(db)))
if len(targets) != 3:
    raise ImproperlyConfigured("Use separate Redis databases or instances.")
if not _RENDER:
    CELERY_BROKER_USE_SSL = {"ssl_cert_reqs": "required", "ssl_check_hostname": True}
    CACHES["default"]["OPTIONS"]["ssl_check_hostname"] = True
    CHANNEL_LAYERS["default"]["CONFIG"]["hosts"][0]["ssl_check_hostname"] = True

# Only enable attachments on a persistent private mount with a scanner.
if os.getenv("PRIVATE_FILE_ROOT"):
    PRIVATE_FILE_ROOT = Path(required("PRIVATE_FILE_ROOT"))
    CLAMDSCAN = Path(required("CLAMDSCAN"))
    if (not PRIVATE_FILE_ROOT.is_absolute() or not PRIVATE_FILE_ROOT.is_dir()
            or not CLAMDSCAN.is_absolute() or not CLAMDSCAN.is_file()
            or not os.access(CLAMDSCAN, os.X_OK)):
        raise ImproperlyConfigured("Check the private mount and absolute clamdscan executable path.")

# Never include request bodies, cookies or credentials in application logs.
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django": {"handlers": ["console"], "level": "WARNING", "propagate": False}},
}
