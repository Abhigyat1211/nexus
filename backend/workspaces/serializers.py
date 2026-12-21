from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import NotFound

from accounts.serializers import PublicUserSerializer
from common.serializers import StrictInput
from .models import Role, Workspace, WorkspaceMembership


class WorkspaceOutput(serializers.ModelSerializer):
    created_by = PublicUserSerializer()
    my_role = serializers.SerializerMethodField()

    @extend_schema_field(serializers.ChoiceField(choices=Role.choices))
    def get_my_role(self, workspace):
        # Membership can disappear between the workspace and prefetch queries.
        if not workspace.caller_memberships:
            raise NotFound()
        return workspace.caller_memberships[0].role

    class Meta:
        model = Workspace
        fields = ("id", "name", "description", "created_by", "created_at", "updated_at", "my_role")


class MembershipOutput(serializers.ModelSerializer):
    user = PublicUserSerializer()

    class Meta:
        model = WorkspaceMembership
        fields = ("id", "user", "role", "joined_at")


class WorkspaceCreate(StrictInput):
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(required=False, allow_blank=True)


class WorkspacePatch(WorkspaceCreate):
    name = serializers.CharField(max_length=120, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one field.")
        return attrs


class MemberAdd(StrictInput):
    username = serializers.CharField(max_length=150, trim_whitespace=False)
    role = serializers.ChoiceField(choices=Role.choices, default=Role.MEMBER)


class RolePatch(StrictInput):
    role = serializers.ChoiceField(choices=Role.choices)
