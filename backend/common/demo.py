"""Public product tour. No model queries, user credentials or private resource links."""
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .throttles import ScopedThrottle


class ExampleTask(serializers.Serializer):
    title = serializers.CharField()
    status = serializers.CharField()
    owner = serializers.CharField()
    requires = serializers.CharField(allow_blank=True)


class DemoSnapshot(serializers.Serializer):
    name = serializers.CharField()
    tasks = ExampleTask(many=True)


class Demo(GenericAPIView):
    """Read-only fictional workspace. Always independent of the caller's account."""
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle]
    throttle_scope = "demo"
    serializer_class = DemoSnapshot

    def get(self, request):
        return Response({"name": "Core Platform", "tasks": [
            dict(title="Define release criteria", status="APPROVED", owner="Mira", requires=""),
            dict(title="Review API changes", status="SUBMITTED", owner="Dev", requires="Define release criteria"),
            dict(title="Run integration checks", status="TODO", owner="Noor", requires="Review API changes"),
            dict(title="Update the release guide", status="IN_PROGRESS", owner="Mira", requires=""),
        ]})
