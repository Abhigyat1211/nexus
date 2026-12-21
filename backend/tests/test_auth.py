from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings
from redis.exceptions import ConnectionError
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from accounts.models import User
from accounts.serializers import PublicUserSerializer

ROOT = "/api/v1/auth/"
COOKIE = "refresh_token"


class AuthTests(TestCase):
    def setUp(self):
        # A fresh throttle identity per test keeps real Redis counters independent.
        self.client = APIClient(enforce_csrf_checks=True, REMOTE_ADDR=str(uuid4()))
        self.credentials = {"username": "alice", "password": "Q!z-" + uuid4().hex + "-W@p"}
        self.registration = {**self.credentials, "email": " Alice@Example.org "}
        response = self.client.get(ROOT + "csrf/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.csrf = response.json()["csrf_token"]
        self.assertNotEqual(self.csrf, response.cookies["csrftoken"].value)

    def post(self, action, data=None, **headers):
        return self.client.post(ROOT + action + "/", data or {}, format="json",
                                HTTP_X_CSRFTOKEN=self.csrf, **headers)

    def login(self):
        self.assertEqual(self.post("register", self.registration).status_code, 201)
        response = self.post("login", self.credentials)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"access", "user", "csrf_token"})
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotEqual(self.csrf, response.json()["csrf_token"])
        self.csrf = response.json()["csrf_token"]
        return response

    def test_registration(self):
        response = self.post("register", self.registration)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.json()), {"id", "username", "first_name", "last_name", "email"})
        self.assertEqual(response.json()["email"], "alice@example.org")
        self.assertNotIn(COOKIE, response.cookies)
        self.assertNotIn("sessionid", response.cookies)
        self.assertNotIn("email", PublicUserSerializer(User.objects.get()).data)
        self.assertEqual(self.client.get(ROOT + "me/").status_code, 401)
        for changes, field in [
            ({"username": "bob", "email": "ALICE@example.org"}, "email"),
            ({"email": "bob@example.org"}, "username"),
            ({"password": "123"}, "password"),
            ({"is_staff": True}, "is_staff"),
        ]:
            result = self.post("register", {**self.registration, **changes})
            self.assertEqual(result.status_code, 400)
            self.assertIn(field, result.json())

    def test_csrf_on_every_post(self):
        for action in ["register", "login", "refresh", "logout"]:
            self.assertEqual(self.client.post(ROOT + action + "/").status_code, 403)
            self.assertEqual(self.post(action, HTTP_ORIGIN="https://foreign.invalid").status_code, 403)
        previous = self.csrf
        self.login()
        self.assertEqual(self.client.post(ROOT + "refresh/", HTTP_X_CSRFTOKEN=previous).status_code, 403)
        del self.client.cookies["csrftoken"]
        self.assertEqual(self.post("logout").status_code, 403)

    def test_credentials(self):
        self.login()
        unknown = self.post("login", {**self.credentials, "username": "unknown"})
        wrong = self.post("login", {**self.credentials, "password": "wrong"})
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(unknown.json(), wrong.json())
        self.assertEqual(self.post("login", {**self.credentials, "role": "ADMIN"}).status_code, 400)
        self.assertEqual(self.post("refresh", {"refresh": "body"}).status_code, 400)

    def test_lifecycle(self):
        response = self.login()
        cookie = response.cookies[COOKIE]
        self.assertTrue(cookie["httponly"] and cookie["secure"])
        self.assertEqual(cookie["path"], ROOT)
        self.assertEqual(cookie["domain"], "")
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertIn(int(cookie["max-age"]), range(604790, 604801))
        old = RefreshToken(cookie.value)
        access = AccessToken(response.json()["access"])
        self.assertEqual(access["exp"] - access["iat"], 600)
        self.assertEqual(old["exp"] - old["iat"], 604800)
        self.assertEqual(self.client.get(ROOT + "me/").status_code, 401)
        headers = {"HTTP_AUTHORIZATION": "Bearer " + str(access)}
        self.assertEqual(self.client.get(ROOT + "me/", **headers).json(), response.json()["user"])
        rotated = self.post("refresh")
        self.assertEqual(rotated.status_code, 200)
        self.assertEqual(set(rotated.json()), {"access"})
        self.assertIn("no-store", rotated["Cache-Control"])
        new = rotated.cookies[COOKIE].value
        self.assertNotEqual(new, cookie.value)
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=old["jti"]).exists())
        self.client.cookies[COOKIE] = cookie.value
        self.assertEqual(self.post("refresh").status_code, 401)
        self.client.cookies[COOKIE] = new
        logout = self.post("logout")
        self.assertEqual(logout.status_code, 204)
        self.assertEqual(logout.content, b"")
        self.assertEqual(logout.cookies[COOKIE]["path"], ROOT)
        self.assertEqual(int(logout.cookies[COOKIE]["max-age"]), 0)
        self.client.cookies[COOKIE] = new
        self.assertEqual(self.post("refresh").status_code, 401)
        self.assertEqual(self.client.get(ROOT + "me/", **headers).status_code, 200)

    @override_settings(REFRESH_COOKIE_SECURE=False)
    def test_invalid_tokens(self):
        self.assertEqual(self.post("refresh").status_code, 401)
        self.assertEqual(self.post("logout").status_code, 204)
        login = self.login()
        self.assertFalse(login.cookies[COOKIE]["secure"])
        expired = RefreshToken(login.cookies[COOKIE].value)
        expired.set_exp(lifetime=timedelta(seconds=-10))
        for value in ("broken", login.json()["access"], str(expired)):
            self.client.cookies[COOKIE] = value
            self.assertEqual(self.post("refresh").status_code, 401)
            self.assertEqual(self.post("logout").status_code, 204)
        self.assertEqual(self.client.get(ROOT + "me/", HTTP_AUTHORIZATION="Bearer broken").status_code, 401)

    def test_disabled_user(self):
        login = self.login()
        User.objects.update(is_active=False)
        bearer = "Bearer " + login.json()["access"]
        self.assertEqual(self.client.get(ROOT + "me/", HTTP_AUTHORIZATION=bearer).status_code, 401)
        self.assertEqual(self.post("refresh").status_code, 401)
        self.assertEqual(self.post("login", self.credentials).status_code, 401)

    def test_empty_body_and_expired_access(self):
        login = self.login()
        expired = AccessToken(login.json()["access"])
        expired.set_exp(lifetime=timedelta(seconds=-10))
        self.assertEqual(self.client.get(ROOT + "me/", HTTP_AUTHORIZATION="Bearer " + str(expired)).status_code, 401)
        for action, status in [("refresh", 200), ("logout", 204)]:
            response = self.client.generic("POST", ROOT + action + "/", HTTP_X_CSRFTOKEN=self.csrf)
            self.assertEqual(response.status_code, status)

    def test_throttle_and_cache_failure(self):
        for _ in range(10):
            self.assertEqual(self.post("login").status_code, 400)
        limited = self.post("login", HTTP_X_FORWARDED_FOR="192.0.2.1")
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited)
        with patch("django.core.cache.cache.get", side_effect=ConnectionError):
            self.assertEqual(self.post("refresh").status_code, 503)
