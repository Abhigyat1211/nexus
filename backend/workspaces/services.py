from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from accounts.models import User
from chat.live import access_changed
from chat.models import ChatChannel, ChannelReadState
from activity.models import Action
from activity.services import record_event
from events.services import emit
from common.errors import Conflict
from dashboard.invalidation import invalidate_after_commit
from tasks.selectors import check_membership_change
from .models import Role, Workspace, WorkspaceMembership
from .selectors import current_membership, require_admin, scoped_member


def lock_workspace(actor, workspace_id):
    # All writers take this first lock, then re-read permissions after any wait.
    workspace = get_object_or_404(Workspace.objects.select_for_update(), pk=workspace_id)
    membership = current_membership(actor, workspace_id)
    workspace.caller_memberships = [membership]
    return workspace, membership


@transaction.atomic
def create_workspace(actor, *, name, description=""):
    # A new workspace has no existing row to lock.
    workspace = Workspace.objects.create(name=name, description=description, created_by=actor)
    ChatChannel.objects.create(workspace=workspace, name="general", created_by=actor)
    creator = WorkspaceMembership.objects.create(workspace=workspace, user=actor, role=Role.ADMIN)
    record_event(workspace, actor, Action.WORKSPACE_CREATED, name=name)
    invalidate_after_commit(workspace.pk, actor.pk)
    workspace.caller_memberships = [creator]
    return workspace


@transaction.atomic
def update_workspace(actor, workspace_id, *, name=None, description=None):
    workspace, caller = lock_workspace(actor, workspace_id)
    require_admin(caller)
    changes = {}
    for field, value in (("name", name), ("description", description)):
        previous = getattr(workspace, field)
        if value is not None and previous != value:
            changes[field] = {"from": previous, "to": value}
            setattr(workspace, field, value)
    if changes:
        workspace.save(update_fields=[*changes, "updated_at"])
        record_event(workspace, actor, Action.WORKSPACE_UPDATED, changes=changes)
    return workspace


def add_member(actor, workspace_id, *, username, role=Role.MEMBER):
    try:
        with transaction.atomic():
            workspace, caller = lock_workspace(actor, workspace_id)
            require_admin(caller)
            user = User.objects.filter(username=username, is_active=True).first()
            if user is None:
                raise ValidationError({"username": ["Username unavailable."]})
            member = WorkspaceMembership.objects.create(workspace=workspace, user=user, role=role)
            # Joining does not turn past conversations into unread messages.
            ChannelReadState.objects.bulk_create([
                ChannelReadState(channel_id=pk, user=user, last_read_sequence=seq)
                for pk, seq in workspace.channels.filter(last_sequence__gt=0).values_list("pk", "last_sequence")
            ])
            access_changed(workspace.pk, user.pk)
            record_event(workspace, actor, Action.MEMBER_ADDED,
                         membership_id=member.pk, user_id=user.pk, role=role)
            emit("MEMBER_ADDED", workspace, actor, "MEMBERSHIP", member.pk, [user.pk], mutation=member.pk)
            invalidate_after_commit(workspace.pk, user.pk)
            return member
    except IntegrityError as exc:
        # Translate the named constraint only after leaving the failed transaction.
        diag = getattr(exc.__cause__, "diag", None)
        if getattr(diag, "constraint_name", None) == "membership_workspace_user_uniq":
            raise Conflict("User is already a member.", "duplicate_membership") from exc
        raise


def ensure_admin_remains(workspace, member):
    other_admins = workspace.memberships.filter(role=Role.ADMIN, user__is_active=True)
    if not other_admins.exclude(pk=member.pk).exists():
        raise Conflict("Keep at least one active admin.", "last_admin")


def locked_member(actor, workspace_id, membership_id):
    workspace, caller = lock_workspace(actor, workspace_id)
    member = scoped_member(workspace.pk, membership_id)
    require_admin(caller)
    return workspace, member


@transaction.atomic
def change_role(actor, workspace_id, membership_id, *, role):
    workspace, member = locked_member(actor, workspace_id, membership_id)
    if member.role == role:
        return member
    if role == Role.MEMBER:
        ensure_admin_remains(workspace, member)
        check_membership_change(workspace, member, removing=False)
    previous = member.role
    member.role = role
    member.save(update_fields=["role"])
    access_changed(workspace.pk, member.user_id)
    record_event(workspace, actor, Action.MEMBER_ROLE_CHANGED, membership_id=member.pk,
                 user_id=member.user_id, from_role=previous, to_role=role)
    invalidate_after_commit(workspace.pk, member.user_id)
    return member


@transaction.atomic
def remove_member(actor, workspace_id, membership_id):
    workspace, member = locked_member(actor, workspace_id, membership_id)
    ensure_admin_remains(workspace, member)
    check_membership_change(workspace, member, removing=True)
    ChannelReadState.objects.filter(channel__workspace=workspace, user_id=member.user_id).delete()
    member.delete()
    access_changed(workspace.pk, member.user_id)
    record_event(workspace, actor, Action.MEMBER_REMOVED, membership_id=membership_id,
                 user_id=member.user_id, role=member.role)
    invalidate_after_commit(workspace.pk, member.user_id)
