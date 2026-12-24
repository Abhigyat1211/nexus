from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from accounts.serializers import PublicUserSerializer
from common.pagination import CreatedCursor
from common.serializers import StrictInput
from common.throttles import GeneralThrottle, ScopedThrottle
from tasks.selectors import task_detail
from tasks.serializers import id_list
from . import services
from .models import TaskComment


class CommentInput(StrictInput):
    body = serializers.CharField(max_length=4000)
    mentioned_user_ids = id_list(10, required=False)


class CommentOutput(serializers.ModelSerializer):
    author = PublicUserSerializer()
    mentioned_users = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()
    can_delete = serializers.SerializerMethodField()

    @extend_schema_field(PublicUserSerializer(many=True))
    def get_mentioned_users(self, row):
        return PublicUserSerializer([m.user for m in row.visible_mentions], many=True).data

    def get_can_edit(self, row) -> bool:
        return not row.deleted_at and row.author_id == self.context["request"].user.pk

    def get_can_delete(self, row) -> bool:
        return not row.deleted_at and (self.get_can_edit(row) or self.context["view"].task.viewer.role == "ADMIN")

    class Meta:
        model = TaskComment
        fields = ("id", "task", "author", "body", "mentioned_users", "created_at", "edited_at",
                  "deleted_at", "can_edit", "can_delete")


class CommentMixin:
    serializer_class = CommentOutput
    queryset = TaskComment.objects.none()
    parser_classes = [JSONParser]
    throttle_classes = [GeneralThrottle, ScopedThrottle]

    def initial(self, request, workspace_id, task_id, **kwargs):
        self.throttle_scope = "comment" if request.method in ("POST", "PATCH", "DELETE") else None
        super().initial(request, workspace_id, task_id, **kwargs)
        self.task = task_detail(request.user, workspace_id, task_id)

    def write(self, request, status, **kwargs):
        data = CommentInput(data=request.data)
        data.is_valid(raise_exception=True)
        row = services.write(request.user, **kwargs, **data.validated_data)
        return Response(self.get_serializer(row).data, status=status)


class CommentList(CommentMixin, ListAPIView):
    pagination_class = CreatedCursor

    def get_queryset(self):
        return services.comments(self.task)

    @extend_schema(request=CommentInput, responses={201: CommentOutput})
    def post(self, request, **kwargs):
        """Visible task only. Mention IDs must independently have task access."""
        return self.write(request, 201, **kwargs)


class CommentDetail(CommentMixin, GenericAPIView):
    @extend_schema(request=CommentInput, responses=CommentOutput)
    def patch(self, request, **kwargs):
        """Author only. Omit mention IDs to retain them or supply a replacement list."""
        return self.write(request, 200, **kwargs)

    @extend_schema(responses={204: None})
    def delete(self, request, **kwargs):
        """Author or Admin. Leaves a blank tombstone in cursor history."""
        StrictInput(data=request.data).is_valid(raise_exception=True)
        services.write(request.user, delete=True, **kwargs)
        return Response(status=204)
