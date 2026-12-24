"""Private preflight for deployment jobs. No health endpoint or secret-bearing errors."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from redis import Redis


class Command(BaseCommand):
    help = "Check PostgreSQL and the cache, broker and realtime Redis connections."

    def handle(self, **options):
        failed = []
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:
            failed.append("postgres")
        for name, url in (
            ("cache", settings.CACHES["default"]["LOCATION"]),
            ("broker", settings.CELERY_BROKER_URL),
            ("realtime", settings.WS_REDIS_URL),
        ):
            try:
                with Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3) as client:
                    client.ping()
            except Exception:
                # Connection exceptions can include provider-specific connection strings.
                failed.append(name)
        if failed:
            raise CommandError("Unavailable services: " + ", ".join(failed))
        self.stdout.write("PostgreSQL, cache, broker and realtime connections succeeded.")
