from .base import *

DEBUG = True
WS_ORIGINS = WS_ORIGINS or ("http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000")
CELERY_BROKER_URL = CELERY_BROKER_URL or required("REDIS_URL").rsplit("/", 1)[0] + "/2"
PRIVATE_FILE_ROOT = BASE_DIR.parent / ".private-files"
ENABLE_API_DOCS = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE = REFRESH_COOKIE_SECURE = False
