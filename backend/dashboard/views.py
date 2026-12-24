from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .selectors import dashboard


class Metrics(serializers.Serializer):
    total = serializers.IntegerField()
    pending = serializers.IntegerField()
    completed = serializers.IntegerField()
    blocked = serializers.IntegerField()
    overdue = serializers.IntegerField()
    awaiting_approval = serializers.IntegerField()
    completion_rate = serializers.FloatField()


class DashboardOutput(serializers.Serializer):
    scope = serializers.ChoiceField(choices=["WORKSPACE", "PERSONAL"])
    as_of_date = serializers.DateField()
    summary = Metrics()
    assigned_to_me = Metrics()
    participating_in = Metrics()
    collaborating_on = Metrics()


class DashboardView(APIView):
    @extend_schema(responses=DashboardOutput)
    def get(self, request, workspace_id):
        """Admins receive workspace and personal counts. Members receive personal counts only."""
        result = dashboard(request.user, workspace_id)
        return Response(DashboardOutput(result).data, headers={"Cache-Control": "private, no-store"})
