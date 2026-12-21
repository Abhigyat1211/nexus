from getpass import getpass

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import User
from accounts.serializers import Registration
from accounts.services import register_user
from workspaces.models import Role, Workspace
from workspaces.services import add_member, create_workspace


NAMES = ("demo_alice", "demo_bob", "demo_cara", "demo_dan", "demo_eve")
ROSTER = dict(zip(NAMES, [Role.ADMIN, Role.ADMIN, Role.MEMBER, Role.MEMBER]))
TITLE = "Nexus demo"


class Command(BaseCommand):
    help = "Create five local demo users and a four-person workspace once."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("This command is for local development only.")
        existing = User.objects.filter(username__in=NAMES)
        if existing.exists():
            workspace = Workspace.objects.filter(created_by__username=NAMES[0], name=TITLE).first()
            if (existing.count() == len(NAMES) and workspace and
                    dict(workspace.memberships.values_list("user__username", "role")) == ROSTER):
                self.stdout.write(f"Demo already present in workspace {workspace.pk}.")
                return
            raise CommandError("Demo names in use. Existing accounts and roles left unchanged.")

        password = getpass("New local demo password for all five accounts: ")
        registrations = []
        for name in NAMES:
            form = Registration(data={"username": name, "email": f"{name}@example.invalid",
                                      "password": password})
            if not form.is_valid():
                raise CommandError(str(form.errors))
            registrations.append(form.validated_data)

        # Use the same services and activity rules as real API writes.
        with transaction.atomic():
            users = [register_user(**data) for data in registrations]
            workspace = create_workspace(users[0], name=TITLE)
            for user in users[1:4]:
                add_member(users[0], workspace.pk, username=user.username, role=ROSTER[user.username])
        self.stdout.write(f"Created workspace {workspace.pk}. {NAMES[-1]} remains outside.")
