from datetime import timedelta
from getpass import getpass

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from accounts.models import User
from accounts.serializers import Registration
from accounts.services import register_user
from config.local import check_local_storage
from tasks.dates import business_today
from tasks.models import Decision, Priority
from tasks.services import create_task, review_task, start_task, submit_task
from workspaces.models import Role, Workspace
from workspaces.services import add_member, create_workspace


NAMES = ("mentor_alice", "mentor_bob", "mentor_cara", "mentor_dana")
PRIMARY = "Mentor Engineering"
SECONDARY = "Mentor Research"


class Command(BaseCommand):
    help = "Create a local two-workspace mentor demo without resetting existing records."

    def handle(self, *args, **options):
        if settings.SETTINGS_MODULE == "config.settings.test":
            database, cache_number = "nexus_test", 1
        elif settings.SETTINGS_MODULE == "config.settings.dev" and settings.DEBUG:
            database, cache_number = "nexus_dev", 0
        else:
            raise CommandError("The mentor seed is local only.")
        for alias in ("default", "dashboard"):
            check_local_storage(connection.settings_dict, settings.CACHES[alias]["LOCATION"],
                                database, cache_number)

        existing = User.objects.filter(username__in=NAMES)
        if existing.exists():
            if (existing.count() == 4 and
                    Workspace.objects.filter(name=PRIMARY, created_by__username=NAMES[0]).exists() and
                    Workspace.objects.filter(name=SECONDARY, created_by__username=NAMES[3]).exists()):
                self.stdout.write("Demo already present. No changes made.")
                return
            raise CommandError("A demo username is taken. No existing accounts were modified.")

        password = getpass("New local-only password for all four demo accounts: ")
        registrations = []
        for name in NAMES:
            form = Registration(data={"username": name, "email": f"{name}@example.invalid",
                                      "password": password})
            if not form.is_valid():
                raise CommandError(str(form.errors))
            registrations.append(form.validated_data)

        with transaction.atomic():
            alice, bob, cara, dana = [register_user(**fields) for fields in registrations]
            primary = create_workspace(alice, name=PRIMARY)
            add_member(alice, primary.pk, username=bob.username, role=Role.ADMIN)
            add_member(alice, primary.pk, username=cara.username)
            self.create_examples(alice, bob, cara, primary.pk)

            # Dana is outside Engineering. Alice has a different role in Research.
            secondary = create_workspace(dana, name=SECONDARY)
            add_member(dana, secondary.pk, username=alice.username)
            create_task(dana, secondary.pk, title="Private research", assigned_to=dana.pk,
                        deadline=business_today())
        self.stdout.write(f"Created Engineering {primary.pk} and Research {secondary.pk}.")

    def create_examples(self, alice, bob, cara, workspace_id):
        today = business_today()
        create_task(alice, workspace_id, title="Prepare schema", assigned_to=cara.pk,
                    priority=Priority.HIGH, deadline=today)
        late = create_task(alice, workspace_id, title="Check migration", assigned_to=bob.pk,
                           deadline=today - timedelta(days=1))
        start_task(bob, workspace_id, late.pk)
        pending = create_task(alice, workspace_id, title="Review API", assigned_to=cara.pk,
                              deadline=today + timedelta(days=1))
        start_task(cara, workspace_id, pending.pk)
        submit_task(cara, workspace_id, pending.pk, notes="API examples ready.")
        done = create_task(alice, workspace_id, title="Verify indexes", assigned_to=alice.pk,
                           deadline=today)
        start_task(alice, workspace_id, done.pk)
        _, attempt = submit_task(alice, workspace_id, done.pk, notes="Checked query plan.")
        review_task(bob, workspace_id, done.pk, submission_id=attempt.pk, decision=Decision.APPROVED)
