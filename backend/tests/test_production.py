"""Exercise deployment settings in a fresh interpreter with no real credentials."""
import os
import subprocess
import sys
from secrets import token_urlsafe

from django.conf import settings
from django.test import SimpleTestCase


class Deployment(SimpleTestCase):
    def check_config(self, **changes):
        env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP") if k in os.environ}
        env.update(
            DJANGO_SETTINGS_MODULE="config.settings.prod", DJANGO_ALLOWED_HOSTS="app.example.org",
            DJANGO_SECRET_KEY=token_urlsafe(64), JWT_SIGNING_KEY=token_urlsafe(64),
            PGHOST="postgres.invalid", PGDATABASE="sample", PGUSER="sample",
            PGPASSWORD=token_urlsafe(), PGPORT="5432", REDIS_URL="rediss://redis.invalid/0",
            WS_REDIS_URL="rediss://redis.invalid/1", CELERY_BROKER_URL="rediss://redis.invalid/2",
            WS_ORIGINS="https://app.example.org",
        )
        env.update(changes)
        return subprocess.run(
            [sys.executable, "manage.py", "check", "--deploy"],
            env=env, cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=30,
        )

    def test_deploy(self):
        check = self.check_config()
        self.assertEqual(check.returncode, 0, check.stderr)
        # Subdomain coverage and preload require a decision by the DNS owner.
        for line in check.stderr.splitlines():
            if ": (" in line:
                self.assertTrue(any(code in line for code in ("security.W005", "security.W021")), line)

    def test_render_demo(self):
        options = dict(DJANGO_SETTINGS_MODULE="config.settings.render",
                       RENDER_EXTERNAL_HOSTNAME="nexus-api.onrender.com",
                       VERCEL_HOST="nexus-demo.vercel.app",
                       INTERNAL_REDIS_URL="redis://red-test:6379")
        check = self.check_config(**options)
        self.assertEqual(check.returncode, 0, check.stderr)
        for key, value in (("INTERNAL_REDIS_URL", "redis://red-test.example.org:6379"),
                           ("VERCEL_HOST", "*.vercel.app")):
            self.assertIn("ImproperlyConfigured:", self.check_config(**{**options, key: value}).stderr)

    def test_invalid_configuration(self):
        for key, value in [
            ("WS_ORIGINS", "http://app.example.org"), ("DJANGO_ALLOWED_HOSTS", "*"),
            ("CELERY_BROKER_URL", ""), ("WS_REDIS_URL", "rediss://redis.invalid/0"),
            ("REDIS_URL", "redis://redis.invalid/0"), ("PRIVATE_FILE_ROOT", "/private"),
        ]:
            with self.subTest(key=key):
                result = self.check_config(**{key: value})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ImproperlyConfigured:", result.stderr)
