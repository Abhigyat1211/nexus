from datetime import datetime

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from accounts.serializers import PublicUserSerializer
from .models import Attachment
from .linking import LIFETIME


@extend_schema_field({"type": "string", "format": "binary"})
class UploadField(serializers.FileField):
    pass


class UploadInput(serializers.Serializer):
    client_upload_id = serializers.UUIDField()
    file = UploadField()


class FileOutput(serializers.ModelSerializer):
    uploaded_by = PublicUserSerializer()
    linked = serializers.BooleanField(default=True)
    expires_at = serializers.SerializerMethodField()

    def get_expires_at(self, row) -> datetime | None:
        return None if getattr(row, "linked", True) else row.created_at + LIFETIME

    class Meta:
        model = Attachment
        fields = ("id", "original_name", "content_type", "size_bytes", "sha256", "status",
                  "uploaded_by", "created_at", "ready_at", "failure_code", "linked", "expires_at")
