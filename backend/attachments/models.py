from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q


class State(models.TextChoices):
    PENDING = "PENDING"
    READY = "READY"
    FAILED = "FAILED"
    DELETED = "DELETED"


class Attachment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    task = models.ForeignKey("tasks.Task", on_delete=models.PROTECT, related_name="attachments", db_index=False)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    client_upload_id = models.UUIDField()
    original_name = models.CharField(max_length=255)
    storage_key = models.CharField(max_length=512, unique=True)
    content_type = models.CharField(max_length=100)
    size_bytes = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    failure_code = models.CharField(max_length=40, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    ready_at = models.DateTimeField(null=True)
    deleted_at = models.DateTimeField(null=True)
    cleanup_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "uploaded_by", "client_upload_id"], name="upload_retry_unique"),
            models.CheckConstraint(condition=Q(size_bytes__range=(1, 10485760)), name="attachment_size_valid"),
            models.CheckConstraint(condition=Q(sha256__regex="^[a-f0-9]{64}$"), name="attachment_digest_valid"),
            models.CheckConstraint(name="attachment_state_valid", condition=(
                Q(status=State.PENDING, ready_at=None, deleted_at=None, cleanup_at=None, failure_code=None)
                | Q(status=State.READY, ready_at__isnull=False, deleted_at=None, cleanup_at=None, failure_code=None)
                | Q(status=State.FAILED, ready_at=None, deleted_at=None, failure_code__isnull=False)
                | Q(status=State.DELETED, deleted_at__isnull=False)
            )),
        ]
        indexes = [
            models.Index(fields=["task", "status", "created_at"], name="draft_list_idx"),
            models.Index(fields=["status", "updated_at"], name="file_reconcile_idx"),
        ]  # The retry constraint also indexes (task, uploaded_by).


class SubmissionAttachment(models.Model):
    submission = models.ForeignKey("tasks.Submission", related_name="file_links", on_delete=models.PROTECT,
                                   db_index=False)
    attachment = models.ForeignKey(Attachment, related_name="links", on_delete=models.PROTECT)
    linked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["submission", "attachment"], name="submission_file_unique")]
