"""Opt-in real browser run. Django manages the local test database and live server."""
import os
from datetime import timedelta
from secrets import token_urlsafe
import subprocess
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.test import LiveServerTestCase, override_settings
from rest_framework_simplejwt.tokens import AccessToken


@override_settings(CSRF_COOKIE_SECURE=False, REFRESH_COOKIE_SECURE=False)
class BrowserSmoke(LiveServerTestCase):
    host = "127.0.0.1"

    def test_browser(self):
        password = token_urlsafe(32)
        # LiveServerTestCase wraps settings in a holder whose SETTINGS_MODULE is None.
        module = os.environ["DJANGO_SETTINGS_MODULE"]
        self.assertEqual(module, "config.settings.test")
        with override_settings(SETTINGS_MODULE=module), patch(
            "workspaces.management.commands.seed_demo.getpass", return_value=password
        ):
            call_command("seed_demo")
        from tests.live_smoke import LiveSmoke
        from events.outbox import dispatch_batch, consume
        dispatch_batch(consume)
        ws = LiveSmoke.server(self)
        # Accelerate real access expiry in this test process only.
        with patch.object(AccessToken, "lifetime", timedelta(seconds=600 if os.getenv('NEXUS_V2') else 8)):
            subprocess.run(
                ["node", "tests/browser.mjs"],
                cwd=settings.BASE_DIR.parent / "frontend",
                env={**os.environ, "NEXUS_TEST_PASSWORD": password, "NEXUS_TEST_API": self.live_server_url, "NEXUS_TEST_WS": ws},
                timeout=180, check=True,
            )
