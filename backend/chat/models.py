from django.conf import settings
from django.db import models
from django.db.models import Q


class ChatChannel(models.Model):
    workspace = models.ForeignKey("workspaces.Workspace", related_name="channels", on_delete=models.CASCADE,
                                  db_index=False)
    name = models.CharField(max_length=40)
    description = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True)
    last_sequence = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["workspace", "name"], name="channel_workspace_name"),
            models.CheckConstraint(condition=Q(name__regex="^[a-z0-9][a-z0-9-]{0,39}$"), name="channel_slug"),
            models.CheckConstraint(condition=~Q(name="general") | Q(archived_at=None), name="general_active"),
        ]
        indexes = [models.Index(fields=["workspace", "archived_at"], name="workspace_channels")]


class ChatMessage(models.Model):
    channel = models.ForeignKey(ChatChannel, related_name="messages", on_delete=models.CASCADE, db_index=False)
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    client_message_id = models.UUIDField()
    sequence = models.PositiveBigIntegerField()
    body = models.CharField(max_length=4000)
    task_ref = models.ForeignKey("tasks.Task", null=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["channel", "sender", "client_message_id"], name="message_retry"),
            models.UniqueConstraint(fields=["channel", "sequence"], name="channel_sequence"),
            models.CheckConstraint(condition=Q(sequence__gt=0) & ~Q(body__regex=r"^\s*$"), name="message_valid"),
        ]


class ChannelReadState(models.Model):
    channel = models.ForeignKey(ChatChannel, on_delete=models.CASCADE, db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, db_index=False)
    last_read_sequence = models.PositiveBigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["channel", "user"], name="channel_reader")]
        indexes = [models.Index(fields=["user", "channel"], name="reader_channels")]


class MessageMention(models.Model):
    message = models.ForeignKey(ChatMessage, related_name="mentions", on_delete=models.CASCADE, db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, db_index=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["message", "user"], name="message_mention")]
        indexes = [models.Index(fields=["user", "message"], name="user_message_mentions")]
