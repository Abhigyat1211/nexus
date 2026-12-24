from contextlib import contextmanager
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied

from activity.models import Action
from activity.services import record_event
from common.errors import Conflict
from tasks.models import Status, Task
from tasks.services import locked_task, require_status
from workspaces.models import Role, Workspace
from . import storage
from .linking import LIFETIME
from .models import Attachment, State, SubmissionAttachment


def metadata():
    return Attachment.objects.select_related("uploaded_by").annotate(
        linked=Exists(SubmissionAttachment.objects.filter(attachment_id=OuterRef("pk"))))


def visible(task):
    rows = metadata().filter(task=task).exclude(status=State.DELETED)
    if task.viewer.role != Role.ADMIN:
        rows = rows.filter(Q(status=State.READY) | Q(uploaded_by_id=task.viewer.user_id))
    return rows.filter(Q(linked=True) | Q(created_at__gt=timezone.now() - LIFETIME))


def participant(task, uid):
    return task.assigned_to_id == uid or task.collaborators.filter(user_id=uid).exists()


def check_upload(task, uid):
    if not participant(task, uid):
        raise PermissionDenied("Only current participants may upload.")
    require_status(task, Status.IN_PROGRESS)
    storage.root()


def reserve(actor, workspace_id, task_id, client_upload_id, fields):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        check_upload(task, actor.pk)
        previous = task.attachments.filter(uploaded_by=actor, client_upload_id=client_upload_id).first()
        if previous:
            if any(getattr(previous, key) != value for key, value in fields.items()):
                raise Conflict("Upload ID used with different content.", "upload_conflict")
            return previous, False
        drafts = metadata().filter(task=task, linked=False, status__in=[State.PENDING, State.READY])
        if drafts.count() >= settings.MAX_TASK_DRAFTS:
            raise Conflict("Task draft limit reached.", "draft_limit")
        # Include pending writes and tombstones until physical cleanup is confirmed.
        used = Attachment.objects.filter(task__workspace=workspace, cleanup_at=None).aggregate(n=Sum("size_bytes"))
        if (used["n"] or 0) + fields["size_bytes"] > settings.WORKSPACE_STORAGE_QUOTA:
            raise Conflict("Workspace storage quota reached.", "storage_quota")
        return Attachment.objects.create(task=task, uploaded_by=actor, storage_key=uuid4().hex,
                                         client_upload_id=client_upload_id, **fields), True


@contextmanager
def maintenance_lock(row):
    # Background maintenance also handles deleted tasks and revoked uploaders.
    with transaction.atomic():
        workspace = Workspace.objects.select_for_update().get(pk=row.task.workspace_id)
        task = Task.objects.select_for_update().get(pk=row.task_id, workspace=workspace)
        current = Attachment.objects.select_for_update().get(pk=row.pk, task=task)
        yield workspace, task, current


def finalize(row, failure=None):
    # Verify outside locks. A crash here leaves a recoverable PENDING reservation.
    if not failure:
        try:
            if not storage.accept_local(row):
                failure = "validation_failed"
        except (OSError, storage.Unavailable):
            failure = "verification_failed"
    with maintenance_lock(row) as (workspace, task, current):
        if current.status != State.PENDING:
            return current
        uid = current.uploaded_by_id
        if (task.deleted_at or task.status != Status.IN_PROGRESS or not participant(task, uid)
                or not workspace.memberships.filter(user_id=uid, user__is_active=True).exists()):
            failure = "permission_changed"
        if failure:
            current.status = State.FAILED
            current.failure_code = failure
        else:
            current.status = State.READY
            current.ready_at = timezone.now()
            record_event(workspace, current.uploaded_by, Action.ATTACHMENT_READY, task=task,
                         attachment_id=str(current.pk))
        current.save()
        return current


def upload(actor, workspace_id, task_id, client_upload_id, file):
    row, created = reserve(actor, workspace_id, task_id, client_upload_id, storage.inspect_file(file))
    if created:
        try:
            storage.store(row, file)
        except OSError:
            finalize(row, "storage_error")
            raise storage.Unavailable()
        row = finalize(row)
    if row.failure_code == "verification_failed":
        raise storage.Unavailable()
    if row.failure_code == "permission_changed":
        raise NotFound()
    return metadata().get(pk=row.pk), created


def tombstone(workspace, task, row, actor):
    if row.links.exists():
        raise Conflict("Submission files are immutable.", "attachment_referenced")
    row.status = State.DELETED
    row.deleted_at = timezone.now()
    row.save()
    record_event(workspace, actor, Action.ATTACHMENT_REMOVED, task=task, attachment_id=str(row.pk))


def remove(actor, workspace_id, task_id, attachment_id):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        row = get_object_or_404(task.attachments.select_for_update().exclude(status=State.DELETED), pk=attachment_id)
        if caller.role != Role.ADMIN and row.uploaded_by_id != actor.pk:
            if row.status != State.READY:
                raise NotFound()
            raise PermissionDenied("Only the uploader or an admin may remove a draft.")
        if row.links.exists():
            raise Conflict("Submission files are immutable.", "attachment_referenced")
        require_status(task, Status.IN_PROGRESS)
        tombstone(workspace, task, row, actor)
