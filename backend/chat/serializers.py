import re

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers as s

from accounts.serializers import PublicUserSerializer
from common.serializers import StrictInput
from .models import ChatChannel, ChatMessage


class ChannelInput(StrictInput):
    name = s.CharField(max_length=40)
    description = s.CharField(max_length=200, allow_blank=True, required=False)

    def validate_name(self, value):
        if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9-]*", value):
            raise s.ValidationError("Use letters, digits and hyphens, starting with a letter or digit.")
        return value.lower()


class Cursor(s.Serializer):
    last_read_sequence = s.IntegerField()
    unread_count = s.IntegerField()


class ChannelOutput(s.ModelSerializer):
    last_read_sequence = s.IntegerField()
    unread_count = s.IntegerField()

    class Meta:
        model = ChatChannel
        fields = ("id", "workspace", "name", "description", "created_by", "created_at", "updated_at",
                  "archived_at", "last_sequence", "last_read_sequence", "unread_count")


class ReadInput(StrictInput):
    last_read_sequence = s.IntegerField(min_value=0, max_value=2**63-1)


class SendInput(StrictInput):
    client_message_id = s.UUIDField()
    body = s.CharField(max_length=4000)
    mentioned_user_ids = s.ListField(child=s.IntegerField(min_value=1, max_value=2**63-1),
                                     max_length=10, required=False, default=list)
    task_ref_id = s.IntegerField(min_value=1, max_value=2**63-1, required=False)

    def validate_mentioned_user_ids(self, ids):
        if len(set(ids)) != len(ids):
            raise s.ValidationError("Mention each member at most once.")
        return sorted(ids)


class TaskLink(s.Serializer):
    id = s.IntegerField()
    title = s.CharField()


class MessageOutput(s.ModelSerializer):
    sender = PublicUserSerializer()
    mentioned_users = s.SerializerMethodField()
    task_ref = s.SerializerMethodField()
    task_ref_unavailable = s.SerializerMethodField()
    client_message_id = s.UUIDField(allow_null=True)

    @extend_schema_field(PublicUserSerializer(many=True))
    def get_mentioned_users(self, row):
        return PublicUserSerializer([m.user for m in row.mentions.all()], many=True).data

    @extend_schema_field(TaskLink(allow_null=True))
    def get_task_ref(self, row):
        if row.can_view_task:
            return {"id": row.task_ref_id, "title": row.task_ref.title}

    def get_task_ref_unavailable(self, row) -> bool:
        return bool(row.task_ref_id and not row.can_view_task)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if self.context["uid"] != instance.sender_id:
            data.pop("client_message_id")
        return data

    class Meta:
        model = ChatMessage
        fields = ("id", "channel_id", "sequence", "client_message_id", "sender", "body", "created_at",
                  "mentioned_users", "task_ref", "task_ref_unavailable")


class HistoryParams(s.Serializer):
    before_sequence = s.IntegerField(min_value=1, max_value=2**63-1, required=False)
    after_sequence = s.IntegerField(min_value=0, max_value=2**63-1, required=False)
    limit = s.IntegerField(min_value=1, max_value=100, default=50)


class History(s.Serializer):
    results = MessageOutput(many=True)
    next_before_sequence = s.IntegerField(allow_null=True)
    next_after_sequence = s.IntegerField(allow_null=True)
    has_more = s.BooleanField()
    high_water_sequence = s.IntegerField()


class TicketOutput(s.Serializer):
    ticket = s.CharField()
    expires_at = s.DateTimeField()
