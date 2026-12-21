from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from . import selectors, services
from .models import Workspace, WorkspaceMembership
from .serializers import (
    MemberAdd, MembershipOutput, RolePatch, WorkspaceCreate, WorkspaceOutput, WorkspacePatch,
)


def validated(serializer_class, request):
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class WorkspaceList(ListAPIView):
    queryset = Workspace.objects.none()
    serializer_class = WorkspaceOutput
    parser_classes = [JSONParser]

    def get_queryset(self):
        return selectors.visible_workspaces(self.request.user)

    @extend_schema(request=WorkspaceCreate, responses={201: WorkspaceOutput})
    def post(self, request):
        workspace = services.create_workspace(request.user, **validated(WorkspaceCreate, request))
        return Response(WorkspaceOutput(workspace).data, status=201)


class WorkspaceDetail(GenericAPIView):
    serializer_class = WorkspaceOutput
    parser_classes = [JSONParser]

    def get(self, request, workspace_id):
        workspace = get_object_or_404(selectors.visible_workspaces(request.user), pk=workspace_id)
        return Response(WorkspaceOutput(workspace).data)

    @extend_schema(request=WorkspacePatch, responses=WorkspaceOutput)
    def patch(self, request, workspace_id):
        # Deny out-of-scope requests before parsing input, then recheck under lock.
        selectors.require_admin(selectors.current_membership(request.user, workspace_id))
        workspace = services.update_workspace(request.user, workspace_id, **validated(WorkspacePatch, request))
        return Response(WorkspaceOutput(workspace).data)


class MemberList(ListAPIView):
    queryset = WorkspaceMembership.objects.none()
    serializer_class = MembershipOutput
    parser_classes = [JSONParser]

    def get_queryset(self):
        return selectors.directory(self.request.user, self.kwargs["workspace_id"])

    @extend_schema(request=MemberAdd, responses={201: MembershipOutput})
    def post(self, request, workspace_id):
        selectors.require_admin(selectors.current_membership(request.user, workspace_id))
        member = services.add_member(request.user, workspace_id, **validated(MemberAdd, request))
        return Response(MembershipOutput(member).data, status=201)


class MemberDetail(GenericAPIView):
    serializer_class = MembershipOutput
    parser_classes = [JSONParser]

    @extend_schema(request=RolePatch, responses=MembershipOutput)
    def patch(self, request, workspace_id, membership_id):
        caller = selectors.current_membership(request.user, workspace_id)
        selectors.scoped_member(workspace_id, membership_id)
        selectors.require_admin(caller)
        member = services.change_role(request.user, workspace_id, membership_id,
                                      **validated(RolePatch, request))
        return Response(MembershipOutput(member).data)

    @extend_schema(responses={204: None})
    def delete(self, request, workspace_id, membership_id):
        services.remove_member(request.user, workspace_id, membership_id)
        return Response(status=204)
