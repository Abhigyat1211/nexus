from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.generics import ListAPIView

from accounts.serializers import PublicUserSerializer
from .models import Action, ActivityLog
from .selectors import visible_activity


class ActivityOutput(serializers.ModelSerializer):
    actor = PublicUserSerializer()

    class Meta:
        model = ActivityLog
        fields = ("id", "workspace", "task", "actor", "action", "details", "created_at")


class ActivityFilters(serializers.Serializer):
    task_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    action = serializers.ChoiceField(choices=Action.choices, required=False)

    def validate_task_id(self, value):
        if not self.initial_data["task_id"].isascii() or not self.initial_data["task_id"].isdecimal():
            raise serializers.ValidationError("Expected a positive task ID.")
        return value


@extend_schema_view(get=extend_schema(parameters=[ActivityFilters]))
class ActivityList(ListAPIView):
    query_fields = ("task_id", "action")
    queryset = ActivityLog.objects.none()
    serializer_class = ActivityOutput

    def get_queryset(self):
        rows = visible_activity(self.request.user, self.kwargs["workspace_id"])
        # Apply filters after authorization so a guessed task ID cannot widen scope.
        filters = ActivityFilters(data=self.request.query_params)
        filters.is_valid(raise_exception=True)
        return rows.filter(**filters.validated_data)
