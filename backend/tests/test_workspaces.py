from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from threading import Barrier
from unittest.mock import patch

from django.core.management import call_command
from django.db import IntegrityError, connection, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import User
from activity.models import Action, ActivityLog
from common.errors import Conflict
from workspaces import services
from workspaces.models import Role, Workspace, WorkspaceMembership
from workspaces.selectors import visible_workspaces
from workspaces.serializers import WorkspaceOutput

ROOT = "/api/v1/workspaces/"


def account(name, **options):
    return User.objects.create_user(name, email=f"{name}@example.org", **options)


def client_for(user):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {AccessToken.for_user(user)}")
    return client


class WorkspaceTests(TestCase):
    def setUp(self):
        self.owner = account("alice")
        self.bob = account("bob", is_staff=True, is_superuser=True)
        self.other = account("other")
        self.admin = client_for(self.owner)
        self.member = client_for(self.bob)
        self.workspace = services.create_workspace(self.owner, name="Engineering")
        self.url = f"{ROOT}{self.workspace.pk}/"
        self.members = self.url + "members/"
        self.owner_url = self.members + str(self.workspace.memberships.get().pk) + "/"

    def add_bob(self):
        response = self.admin.post(self.members, {"username": "bob"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.json()), {"id", "user", "role", "joined_at"})
        self.assertEqual(response.json()["role"], "MEMBER")
        self.assertNotIn("email", response.json()["user"])
        return self.members + str(response.json()["id"]) + "/"

    @override_settings(DEBUG=True)
    @patch("workspaces.management.commands.seed_workspace.getpass", return_value=token_urlsafe(32))
    def test_seed_is_repeatable(self, prompt):
        call_command("seed_workspace")
        call_command("seed_workspace")
        prompt.assert_called_once()
        demo = Workspace.objects.get(name="Nexus demo")
        self.assertEqual(demo.memberships.filter(role=Role.ADMIN).count(), 2)
        self.assertEqual(demo.memberships.filter(role=Role.MEMBER).count(), 2)
        self.assertEqual(demo.activity_logs.count(), 4)
        outsider = client_for(User.objects.get(username="demo_eve"))
        self.assertEqual(outsider.get(f"{ROOT}{demo.pk}/").status_code, 404)

    def test_creation_and_scoping(self):
        self.assertEqual(APIClient().get(ROOT).status_code, 401)
        created = self.admin.post(ROOT, {"name": "Engineering"}, format="json")
        self.assertEqual(created.status_code, 201)
        data = created.json()
        self.assertEqual(set(data), {"id", "name", "description", "created_by", "my_role",
                                     "created_at", "updated_at"})
        self.assertEqual(data["my_role"], "ADMIN")
        self.assertNotIn("email", data["created_by"])
        self.assertNotEqual(data["id"], self.workspace.pk)
        self.assertEqual(WorkspaceMembership.objects.get(workspace_id=data["id"]).role, Role.ADMIN)
        self.assertEqual(ActivityLog.objects.get(workspace_id=data["id"]).action, Action.WORKSPACE_CREATED)
        self.assertEqual(self.admin.delete(self.url).status_code, 405)
        self.assertEqual(self.member.get(ROOT).json()["count"], 0)
        self.assertEqual(self.member.get(self.url).status_code, 404)
        self.assertEqual(self.member.get(self.members).status_code, 404)
        self.assertEqual(self.member.patch(self.url, {}, format="json").status_code, 404)
        foreign = WorkspaceMembership.objects.get(workspace_id=data["id"])
        self.assertEqual(self.admin.delete(f"{self.members}{foreign.pk}/").status_code, 404)
        self.assertEqual(self.admin.get(ROOT + "?page_size=1").json()["count"], 2)

    def test_current_role_even_for_superuser(self):
        bob_url = self.add_bob()
        self.assertEqual(self.member.get(self.url).json()["my_role"], "MEMBER")
        page = self.member.get(self.members + "?page_size=1").json()
        self.assertEqual(page["count"], 2)
        self.assertEqual(len(page["results"]), 1)
        self.assertTrue(page["next"])
        self.assertEqual(self.member.post(self.members, {"username": "other"}, format="json").status_code, 403)
        self.assertEqual(self.member.patch(self.url, {"name": "X"}, format="json").status_code, 403)
        self.assertEqual(self.member.patch(bob_url, {"role": "ADMIN"}, format="json").status_code, 403)
        self.assertEqual(self.member.delete(self.owner_url).status_code, 403)
        self.assertEqual(self.admin.patch(bob_url, {"role": "ADMIN"}, format="json").status_code, 200)
        # The same bearer token sees the new DB role immediately.
        result = self.member.patch(self.url, {"name": "Platform"}, format="json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["my_role"], "ADMIN")
        self.assertEqual(self.member.delete(self.owner_url).status_code, 204)
        self.assertEqual(self.admin.get(self.url).status_code, 404)
        self.assertEqual(self.member.get(self.url).json()["created_by"]["id"], self.owner.pk)
        self.assertEqual(list(ActivityLog.objects.order_by("id").values_list("action", flat=True)), [
            "WORKSPACE_CREATED", "MEMBER_ADDED", "MEMBER_ROLE_CHANGED", "WORKSPACE_UPDATED", "MEMBER_REMOVED",
        ])
        self.assertEqual(ActivityLog.objects.latest("id").details["user_id"], self.owner.pk)

    def test_last_active_admin(self):
        account("disabled", is_active=False)
        services.add_member(self.owner, self.workspace.pk, username="bob", role=Role.ADMIN)
        User.objects.filter(pk=self.bob.pk).update(is_active=False)
        self.assertEqual(self.admin.delete(self.owner_url).status_code, 409)
        change = self.admin.patch(self.owner_url, {"role": "MEMBER"}, format="json")
        self.assertEqual(change.status_code, 409)
        self.assertEqual(change.json()["code"], "last_admin")
        for username in ["disabled", "missing", "Other"]:
            result = self.admin.post(self.members, {"username": username}, format="json")
            self.assertEqual(result.status_code, 400)
            self.assertEqual(result.json(), {"username": ["Username unavailable."]})

    def test_validation_and_database_constraints(self):
        for fields in [{}, {"name": " "}, {"created_by": 1}, {"description": 1}]:
            self.assertEqual(self.admin.patch(self.url, fields, format="json").status_code, 400)
        self.add_bob()
        duplicate = self.admin.post(self.members, {"username": "bob"}, format="json")
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["code"], "duplicate_membership")
        with self.assertRaises(IntegrityError), transaction.atomic():
            WorkspaceMembership.objects.create(workspace=self.workspace, user=self.bob)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.workspace.memberships.update(role="OWNER")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ActivityLog.objects.update(action="UNKNOWN")
        self.assertEqual(ActivityLog.objects.count(), 2)

    @patch("workspaces.services.record_event", side_effect=RuntimeError("log failed"))
    def test_atomic_rollback(self, record):
        with self.assertRaises(RuntimeError):
            services.create_workspace(self.owner, name="Rollback")
        with self.assertRaises(RuntimeError):
            services.add_member(self.owner, self.workspace.pk, username="bob")
        self.assertEqual(Workspace.objects.count(), 1)
        self.assertEqual(WorkspaceMembership.objects.count(), 1)
        self.assertEqual(ActivityLog.objects.count(), 1)

    def test_filtered_prefetch_constant_queries(self):
        self.add_bob()
        for count in (1, 20):
            if count == 20:
                for i in range(19):
                    services.create_workspace(self.bob, name=f"Workspace {i}")
            with self.assertNumQueries(2):
                rows = list(visible_workspaces(self.bob))
                data = WorkspaceOutput(rows, many=True).data
            self.assertEqual(len(data), count)
            self.assertTrue(all(len(row.caller_memberships) == 1 for row in rows))
            self.assertEqual([r["my_role"] for r in data], ["ADMIN"] * (count - 1) + ["MEMBER"])
            self.assertEqual(self.member.get(ROOT).json()["results"], list(data))


class MembershipRaceTests(TransactionTestCase):
    def test_concurrent_admin_self_demotions(self):
        first, second = account("one"), account("two")
        workspace = services.create_workspace(first, name="Race")
        owner_id = workspace.memberships.get().pk
        added = services.add_member(first, workspace.pk, username="two", role=Role.ADMIN)
        barrier = Barrier(2)

        def demote(actor, membership_id):
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '5s'")
                barrier.wait(timeout=10)
                services.change_role(actor, workspace.pk, membership_id, role=Role.MEMBER)
                return "changed"
            except Conflict as exc:
                return exc.get_codes()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(demote, [first, second], [owner_id, added.pk]))
        self.assertCountEqual(results, ["changed", "last_admin"])
        self.assertEqual(workspace.memberships.filter(role=Role.ADMIN).count(), 1)
        self.assertEqual(ActivityLog.objects.filter(action=Action.MEMBER_ROLE_CHANGED).count(), 1)
