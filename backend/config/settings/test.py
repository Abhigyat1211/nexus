from secrets import token_urlsafe
from uuid import uuid4

from .base import *
ENABLE_API_DOCS = True
from tempfile import TemporaryDirectory
_test_files = TemporaryDirectory(prefix="nexus-test-")
PRIVATE_FILE_ROOT = Path(_test_files.name)

from config.local import check_local_storage

# Test tokens must never be accepted by a running development or production server.
SECRET_KEY = token_urlsafe(64)
SIMPLE_JWT = {**SIMPLE_JWT, "SIGNING_KEY": token_urlsafe(64)}

test_name = required("PGTESTDATABASE")
test_cache = required("TEST_REDIS_URL")
WS_ORIGINS = ("http://localhost:5173",)
WS_REDIS_URL = test_cache.rsplit("/", 1)[0] + "/5"
WS_PREFIX = f"nexus:test:{uuid4()}"
CHANNEL_LAYERS["default"]["CONFIG"]["hosts"][0]["address"] = WS_REDIS_URL
CHANNEL_LAYERS["default"]["CONFIG"]["prefix"] = WS_PREFIX + ":layer"
CELERY_BROKER_URL = test_cache.rsplit("/", 1)[0] + "/3"
# Celery reads the process environment before Django settings, including values from .env.
os.environ["CELERY_BROKER_URL"] = CELERY_BROKER_URL
CELERY_BROKER_TRANSPORT_OPTIONS = {**CELERY_BROKER_TRANSPORT_OPTIONS, "global_keyprefix": f"test-{uuid4()}:"}
check_local_storage(DATABASES["default"], CACHES["default"]["LOCATION"], "nexus_dev", 0)
check_local_storage({**DATABASES["default"], "NAME": test_name}, test_cache, "nexus_test", 1)
DATABASES["default"]["TEST"] = {"NAME": test_name}
CACHES["default"].update(LOCATION=test_cache, KEY_PREFIX=f"nexus-test-{uuid4()}")
CACHES["dashboard"].update(LOCATION=test_cache, KEY_PREFIX=CACHES["default"]["KEY_PREFIX"])
