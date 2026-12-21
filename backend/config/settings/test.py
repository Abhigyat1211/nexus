from secrets import token_urlsafe
from uuid import uuid4

from .base import *
ENABLE_API_DOCS = True

from config.local import check_local_storage

# Test tokens must never be accepted by a running development or production server.
SECRET_KEY = token_urlsafe(64)
SIMPLE_JWT = {**SIMPLE_JWT, "SIGNING_KEY": token_urlsafe(64)}

test_name = required("PGTESTDATABASE")
test_cache = required("TEST_REDIS_URL")
check_local_storage(DATABASES["default"], CACHES["default"]["LOCATION"], "nexus_dev", 0)
check_local_storage({**DATABASES["default"], "NAME": test_name}, test_cache, "nexus_test", 1)
DATABASES["default"]["TEST"] = {"NAME": test_name}
CACHES["default"].update(LOCATION=test_cache, KEY_PREFIX=f"nexus-test-{uuid4()}")
CACHES["dashboard"].update(LOCATION=test_cache, KEY_PREFIX=CACHES["default"]["KEY_PREFIX"])
