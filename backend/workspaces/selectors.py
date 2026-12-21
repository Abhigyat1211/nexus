from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied

from .models import Role, Workspace, WorkspaceMembership


def visible_workspaces(actor):
    # Fetch just the caller's role for each result in one additional query.
    mine = WorkspaceMembership.objects.filter(user=actor, user__is_active=True)
    return (
        Workspace.objects.filter(memberships__in=mine)
        .select_related("created_by")
        .prefetch_related(Prefetch("memberships", queryset=mine, to_attr="caller_memberships"))
        .order_by("-created_at", "-id")
    )


def current_membership(actor, workspace_id):
    return get_object_or_404(
        WorkspaceMembership, workspace_id=workspace_id, user=actor, user__is_active=True
    )


def require_admin(membership):
    if membership.role != Role.ADMIN:
        raise PermissionDenied("Workspace admin access required.", "admin_required")


def directory(actor, workspace_id):
    current_membership(actor, workspace_id)
    return (WorkspaceMembership.objects.filter(workspace_id=workspace_id)
            .select_related("user").order_by("joined_at", "id"))


def scoped_member(workspace_id, membership_id):
    return get_object_or_404(
        WorkspaceMembership.objects.select_related("user"),
        workspace_id=workspace_id, pk=membership_id,
    )
