from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count, Min
from django.utils import timezone

from events.models import OutboxEvent


class Command(BaseCommand):
    help = "Inspect delivery backlog or explicitly retry a corrected DEAD event by UUID."

    def add_arguments(self, parser):
        parser.add_argument("--retry", type=UUID)

    def handle(self, *args, retry=None, **options):
        if retry and not OutboxEvent.objects.filter(pk=retry, status="DEAD").update(
                status="PENDING", attempts=0, available_at=timezone.now(), last_error_code=None):
            raise CommandError("Expected a DEAD event UUID.")
        for row in OutboxEvent.objects.values("status").annotate(count=Count("pk"), oldest=Min("created_at")):
            self.stdout.write(str(row))
        for event in OutboxEvent.objects.filter(status="DEAD").order_by("created_at")[:50]:
            self.stdout.write(f"{event.pk} {event.last_error_code}")
