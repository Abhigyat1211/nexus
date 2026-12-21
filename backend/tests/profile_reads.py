"""Opt-in PostgreSQL profile. Run as a Django test so all fixture writes roll back."""
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from tasks.dates import business_today
from tasks.selectors import task_list
from tasks.services import create_task
from workspaces.services import add_member, create_workspace
from .test_workspaces import ROOT, account, client_for


class ReadProfile(TestCase):
    def test_read_profile(self):
        actor = account("profile_admin")
        client = client_for(actor)
        workspace = create_workspace(actor, name="Profile")
        members = [actor]
        for index in range(19):
            user = account(f"reader{index}")
            members.append(user)
            add_member(actor, workspace.pk, username=user.username)
            create_workspace(actor, name=f"Other {index}")

        today = business_today()
        for index in range(1000):
            create_task(actor, workspace.pk, title=f"Task {index}", deadline=today,
                        assigned_to=members[index % len(members)].pk)

        base = f"{ROOT}{workspace.pk}/"
        for path in [ROOT, base + "members/", base + "tasks/", base + "activity/"]:
            for size in (1, 20):
                with CaptureQueriesContext(connection) as queries:
                    response = client.get(path, {"page_size": size})
                self.assertEqual(len(response.json()["results"]), size)
                print(path, "rows", size, "SQL", len(queries))

        member = client_for(members[1])
        for caller, role in [(client, "admin"), (member, "member")]:
            for state in ("cold", "warm"):
                with CaptureQueriesContext(connection) as queries:
                    result = caller.get(base + "dashboard/")
                self.assertEqual(result.status_code, 200)
                print(role, state, "SQL", len(queries), "aggregates",
                      sum("FILTER (WHERE" in query["sql"] for query in queries))

        # Gather table statistics before inspecting the actual selector with both user joins.
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE tasks_task")
            cursor.execute("ANALYZE accounts_user")
        for user in (actor, members[1]):
            print(user.username)
            print(task_list(user, workspace.pk)[:20].explain(analyze=True, buffers=True))
