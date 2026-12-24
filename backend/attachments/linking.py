from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from common.errors import Conflict
from .models import State, SubmissionAttachment

LIFETIME = timedelta(days=7)


def selected_files(task, ids, caller):
    # Caller holds the workspace and task locks. Deletion uses the same lock order.
    if len(ids) > 5 or len(set(ids)) != len(ids):
        raise ValidationError({"attachment_ids": ["Choose at most five distinct files."]})
    rows = list(task.attachments.select_for_update().filter(pk__in=ids).order_by("pk"))
    if len(rows) != len(ids):
        raise NotFound()
    expiry = timezone.now() - LIFETIME
    for row in rows:
        if row.status != State.READY and row.uploaded_by_id != caller.user_id and caller.role != "ADMIN":
            raise NotFound()
        if row.status != State.READY or (row.created_at <= expiry and not row.links.exists()):
            raise Conflict("Selected file unavailable.", "attachment_not_ready")
    return rows  # Five 10 MiB files also enforce the 50 MiB attempt cap.


def link(attempt, rows):
    SubmissionAttachment.objects.bulk_create([
        SubmissionAttachment(submission=attempt, attachment=row) for row in rows
    ])
