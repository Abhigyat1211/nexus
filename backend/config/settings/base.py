import os
import sys
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
if sys.argv[1:2] == ["test"] and os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.test":
    raise ImproperlyConfigured("Run tests with --settings=config.settings.test only.")
# Deployment environment variables take precedence over local development values.
if os.environ.get("DJANGO_SETTINGS_MODULE") in {"config.settings.dev", "config.settings.test"}:
    load_dotenv(BASE_DIR.parent / ".env", interpolate=False)


def required(name):
    value = os.getenv(name)
    if not value:
        raise ImproperlyConfigured(f"Missing {name}")
    return value


SECRET_KEY = required("DJANGO_SECRET_KEY")
AUTH_USER_MODEL = "accounts.User"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = os.getenv("BUSINESS_TIME_ZONE", "Asia/Kolkata")
STATIC_URL = "static/"

# Redis transports jobs. PostgreSQL retains the authoritative event until consumption.
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL")
CELERY_BROKER_CONNECTION_TIMEOUT = 4
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_DEFAULT_QUEUE = "nexus.events"
CELERY_TASK_ROUTES = {"events.tasks.maintain_files": {"queue": "nexus.storage"}}
CELERY_BROKER_TRANSPORT_OPTIONS = {"global_keyprefix": "nexus:", "socket_timeout": 4,
                                   "socket_connect_timeout": 3, "max_retries": 1}
CELERY_TASK_PUBLISH_RETRY = False
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 90
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULE = {
    "dispatch": {"task": "events.tasks.dispatch", "schedule": 10, "options": {"expires": 10}},
    "deadlines": {"task": "events.tasks.remind", "schedule": 900, "options": {"expires": 900}},
    "files": {"task": "events.tasks.maintain_files", "schedule": 3600, "options": {"expires": 3600}},
}

MAX_PREREQUISITES = 50
PRIVATE_FILE_ROOT = None  # Fail closed until a storage policy is selected.
CLAMDSCAN = None
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TASK_DRAFTS = int(os.getenv("MAX_TASK_DRAFTS", "20"))
WORKSPACE_STORAGE_QUOTA = int(os.getenv("WORKSPACE_STORAGE_QUOTA", str(1024**3)))
DATA_UPLOAD_MAX_NUMBER_FILES = 1
FILE_UPLOAD_MAX_MEMORY_SIZE = 512 * 1024
MAX_COLLABORATORS = int(os.getenv("MAX_COLLABORATORS", "20"))
if not 1 <= MAX_COLLABORATORS <= 100:
    raise ValueError("MAX_COLLABORATORS must be between 1 and 100")

INSTALLED_APPS = [
    'rest_framework',
    'rest_framework_simplejwt.token_blacklist',
    'django_filters',
    'drf_spectacular',
    'drf_spectacular_sidecar',
    'accounts', 'workspaces', 'tasks', 'comments', 'attachments', 'events', 'chat', 'activity', 'dashboard', 'common',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

ASGI_APPLICATION = "config.asgi.application"
WS_ORIGINS = tuple(s.strip() for s in os.getenv("WS_ORIGINS", "").split(",") if s.strip())
if any(not origin.startswith(("http://", "https://")) or "*" in origin for origin in WS_ORIGINS):
    raise ImproperlyConfigured("WS_ORIGINS requires explicit HTTP(S) origins.")
WS_REDIS_URL = os.getenv("WS_REDIS_URL") or required("REDIS_URL").rsplit("/", 1)[0] + "/4"
WS_PREFIX = "nexus:ws"
CHANNEL_LAYERS = {"default": {
    "BACKEND": "channels_redis.core.RedisChannelLayer",
    # The channel layer performs a five-second blocking pop even on healthy idle connections.
    "CONFIG": {"hosts": [{"address": WS_REDIS_URL, "socket_timeout": 12, "socket_connect_timeout": 2}],
               "prefix": WS_PREFIX + ":layer", "capacity": 100,
               "expiry": 30, "group_expiry": 720},
}}
WSGI_APPLICATION = 'config.wsgi.application'


AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": required("PGDATABASE"),
        "USER": required("PGUSER"),
        "PASSWORD": os.getenv("PGPASSWORD", ""),
        "HOST": required("PGHOST"),
        "PORT": required("PGPORT"),
        "OPTIONS": {"connect_timeout": 3},
    }
}
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": required("REDIS_URL"),
        "KEY_PREFIX": "nexus",
        "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2},
    }
}

CACHES["dashboard"] = {
    **CACHES["default"], "KEY_PREFIX": "", "KEY_FUNCTION": "dashboard.cache.redis_key",
}

ENABLE_API_DOCS = False
SPECTACULAR_SETTINGS = {
    "SCHEMA_PATH_PREFIX": "/api/v1",
    "SERVE_INCLUDE_SCHEMA": False,
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    # Swagger's default embedded CSRF value goes stale after the login rotation.
    "SWAGGER_UI_SETTINGS": """(() => {
        let csrf;
        return {
            deepLinking: true, persistAuthorization: false, validatorUrl: null,
            responseInterceptor(response) {
                const url = new URL(response.url, location.href);
                if (url.origin === location.origin && response.ok &&
                    ['/api/v1/auth/csrf/', '/api/v1/auth/login/'].includes(url.pathname)) {
                    csrf = (response.obj || JSON.parse(response.text)).csrf_token;
                }
                return response;
            },
            requestInterceptor(request) {
                const url = new URL(request.url, location.href);
                if (csrf && url.origin === location.origin &&
                    url.pathname.startsWith('/api/v1/auth/') && request.method === 'POST') {
                    request.headers['X-CSRFToken'] = csrf;
                }
                return request;
            }
        };
    })()""",
    "POSTPROCESSING_HOOKS": [
        "drf_spectacular.hooks.postprocess_schema_enums",
        "config.openapi.document_api",
    ],
    "DESCRIPTION": (
        "Start with GET /api/v1/auth/csrf/. Send its masked token as X-CSRFToken with the "
        "csrftoken cookie on all four auth POSTs. Login rotates CSRF, so use the new token "
        "after login. In Swagger execute the CSRF bootstrap first, log in, "
        "then authorize jwtAuth with the access token. Access expires in 10 minutes. The browser "
        "manages the HttpOnly refresh_token cookie under /api/v1/auth/ (SameSite=Lax, Secure in "
        "production). Refresh rotates the seven-day cookie and blacklists its predecessor. "
        "Logout clears it but existing access tokens last until expiry. Roles are workspace-specific."
    ),
    "TITLE": "Nexus API",
    "VERSION": "2.0.0",
    "ENUM_NAME_OVERRIDES": {"WorkspaceRole": "workspaces.models.Role.choices",
                            "TaskStatus": "tasks.models.Status.choices",
                            "AttachmentStatus": "attachments.models.State.choices"},
}

# Protected by default. Public auth views opt in explicitly.
REST_FRAMEWORK = {
    # Trust the socket peer only until a trusted proxy chain is configured.
    "NUM_PROXIES": int(os.getenv("TRUSTED_PROXY_COUNT", "0")),
    "DEFAULT_THROTTLE_CLASSES": ["common.throttles.GeneralThrottle"],
    "DEFAULT_THROTTLE_RATES": {
        "login": "10/min", "register": "5/min", "refresh": "30/min",
        "csrf": "60/min", "logout": "30/min", "user": "120/min", "workflow": "30/min", "comment": "30/min",
        "demo": "30/min", "upload": "10/min",
    },
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "common.pagination.NexusPagination",
    "EXCEPTION_HANDLER": "common.errors.api_exception_handler",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=10),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "SIGNING_KEY": required("JWT_SIGNING_KEY"),
}
if REST_FRAMEWORK["NUM_PROXIES"] < 0:
    raise ImproperlyConfigured("TRUSTED_PROXY_COUNT cannot be negative.")
for scope, default in REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].items():
    REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"][scope] = os.getenv(f"RATE_{scope.upper()}", default)
REFRESH_COOKIE_SECURE = True
if SIMPLE_JWT["SIGNING_KEY"] == SECRET_KEY:
    raise ImproperlyConfigured("Use separate Django and JWT signing keys.")
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE = True
