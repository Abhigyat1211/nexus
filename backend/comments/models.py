from django.conf import settings
from django.db import models


class TaskComment(models.Model):
    task = models.ForeignKey("tasks.Task", related_name="comments", on_delete=models.CASCADE, db_index=False)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    body = models.CharField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True)
    deleted_at = models.DateTimeField(null=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", null=True, on_delete=models.PROTECT)

    class Meta:
        indexes = [models.Index(fields=["task", "-created_at", "-id"], name="comment_timeline")]
        constraints = [
            models.CheckConstraint(name="comment_tombstone", condition=(
                (models.Q(deleted_at=None, deleted_by=None) & ~models.Q(body__regex=r"^\s*$"))
                | models.Q(deleted_at__isnull=False, deleted_by__isnull=False, body="")
            )),
        ]


class CommentMention(models.Model):
    comment = models.ForeignKey(TaskComment, related_name="mentions", on_delete=models.CASCADE, db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, db_index=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["comment", "user"], name="mention_unique")]
        indexes = [models.Index(fields=["user", "comment"], name="mention_user")]
