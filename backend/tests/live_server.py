"""Loopback-only ASGI server for the explicit multi-process test. Never use dev data."""
import os
import sys

import uvicorn


def main():
    if os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.test":
        raise RuntimeError("The isolated test runner is required.")
    from django.conf import settings
    from config.local import check_local_storage

    prefix, port = sys.argv[1:]
    if not prefix.startswith("nexus:test:"):
        raise RuntimeError("Test prefix required")
    settings.DATABASES["default"]["NAME"] = settings.DATABASES["default"]["TEST"]["NAME"]
    check_local_storage(settings.DATABASES["default"], settings.WS_REDIS_URL, "nexus_test", 5)
    settings.WS_ORIGINS = (*settings.WS_ORIGINS, "http://127.0.0.1:5187")
    settings.WS_PREFIX = prefix
    settings.CHANNEL_LAYERS["default"]["CONFIG"]["prefix"] = prefix + ":layer"
    uvicorn.run("config.asgi:application", host="127.0.0.1", port=int(port), lifespan="off",
                ws="websockets-sansio", ws_max_size=16384, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
