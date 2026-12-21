from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from rest_framework.permissions import IsAuthenticated
from rest_framework.settings import api_settings
from rest_framework.test import APIRequestFactory
from rest_framework.request import Request

from common.errors import Conflict, api_exception_handler


class FoundationTests(SimpleTestCase):
    def test_user_defaults(self):
        user = get_user_model()
        self.assertEqual(user.USERNAME_FIELD, "username")
        self.assertEqual(user._meta.pk.get_internal_type(), "BigAutoField")
        self.assertEqual(user.objects.normalize_email(" A@EXAMPLE.org "), "a@example.org")
        with self.assertRaises(ValueError):
            user.objects.create_user("empty", email="   ")

    def test_api_defaults(self):
        self.assertEqual(api_settings.DEFAULT_PERMISSION_CLASSES, [IsAuthenticated])
        pager = api_settings.DEFAULT_PAGINATION_CLASS()
        factory = APIRequestFactory()
        self.assertEqual(pager.get_page_size(Request(factory.get("/"))), 20)
        self.assertEqual(pager.get_page_size(Request(factory.get("/?page_size=500"))), 100)
        response = api_exception_handler(Conflict(code="duplicate"), {})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "duplicate")


class UserDatabaseTests(TestCase):
    def test_email_constraint_and_hashing(self):
        users = get_user_model().objects
        user = users.create_user("alice", " Alice@Example.org ", "sample-only")
        user.refresh_from_db()
        self.assertEqual(user.email, "alice@example.org")
        self.assertTrue(user.check_password("sample-only"))
        # Bulk inserts bypass save(), so the database must catch this duplicate.
        with self.assertRaises(IntegrityError), transaction.atomic():
            users.bulk_create([get_user_model()(username="bob", email="ALICE@example.org")])
