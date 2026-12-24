import re
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from attachments import services, storage
from attachments.models import Attachment, State


class Command(BaseCommand):
    help = "Recover interrupted local uploads, expire drafts and retry private file cleanup."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Perform changes. Default is a dry run.")

    def handle(self, *args, apply=False, **options):
        root = storage.root()
        now = timezone.now()
        cutoff = now - timedelta(hours=24)
        stale = Q(status=State.PENDING, updated_at__lt=now - timedelta(hours=1))
        expired = Q(status=State.READY, created_at__lte=now - services.LIFETIME)
        disposable = Q(status__in=[State.FAILED, State.DELETED], updated_at__lte=cutoff)
        rows = services.metadata().filter(stale | expired | disposable, linked=False, cleanup_at=None)
        errors = 0
        for row in rows.order_by("id").iterator():
            self.stdout.write(f"{row.pk} {row.status}")
            if not apply:
                continue
            try:
                if row.status == State.PENDING:
                    services.finalize(row)
                    continue
                with services.maintenance_lock(row) as (workspace, task, current):
                    if current.links.exists() or current.status != row.status or current.cleanup_at:
                        continue
                    if current.status == State.READY:
                        services.tombstone(workspace, task, current, current.uploaded_by)
                        continue
                # Terminal states cannot be linked. Release SQL locks before touching disk.
                storage.path(row).unlink(missing_ok=True)
                with services.maintenance_lock(row) as (_, _, current):
                    if not current.links.exists() and current.status in (State.DELETED, State.FAILED):
                        current.cleanup_at = timezone.now()
                        current.save(update_fields=["cleanup_at", "updated_at"])
            except OSError:
                errors += 1
        # Only consider opaque local keys with no primary record after a full grace period.
        if root.exists():
            for item in root.iterdir():
                if not re.fullmatch("[a-f0-9]{32}", item.name) or item.is_symlink() or not item.is_file():
                    continue
                if item.stat().st_mtime < cutoff.timestamp() and not Attachment.objects.filter(storage_key=item.name).exists():
                    self.stdout.write("Unreferenced private object")
                    if apply:
                        item.unlink(missing_ok=True)
        if errors:
            raise CommandError(f"{errors} storage operations need retry.")
