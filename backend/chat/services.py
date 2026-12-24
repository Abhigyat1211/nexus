from django.db import transaction
from django.db.models import BigIntegerField, Case, Exists, F, OuterRef, Prefetch, Value, When
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from activity.models import Action
from activity.services import record_event
from common.errors import Conflict
from events.services import emit
from tasks.selectors import visible_tasks
from workspaces.selectors import current_membership, require_admin
from workspaces.services import lock_workspace
from . import limits, live
from .models import ChannelReadState, ChatChannel, ChatMessage, MessageMention
from .serializers import MessageOutput, SendInput


def channels(actor, workspace_id):
    current_membership(actor, workspace_id)
    cursor = ChannelReadState.objects.filter(channel_id=OuterRef("pk"), user=actor)
    return ChatChannel.objects.filter(workspace_id=workspace_id).annotate(
        last_read_sequence=Coalesce(cursor.values("last_read_sequence"), Value(0), output_field=BigIntegerField())
    ).annotate(unread_count=Case(When(archived_at=None, then=F("last_sequence") - F("last_read_sequence")),
                                 default=Value(0), output_field=BigIntegerField())).order_by("id")


@transaction.atomic
def manage(actor, workspace_id, channel_id=None, archive=False, **fields):
    workspace, caller = lock_workspace(actor, workspace_id)
    channel = get_object_or_404(workspace.channels.select_for_update(), pk=channel_id) if channel_id is not None else None
    require_admin(caller)
    if channel and channel.archived_at:
        raise Conflict("Channel is archived.", "channel_archived")
    if channel and channel.name == "general" and (archive or fields.get("name", "general") != "general"):
        raise Conflict("The general channel is reserved.", "reserved_channel")
    if "name" in fields and workspace.channels.filter(name=fields["name"]).exclude(pk=channel_id).exists():
        raise Conflict("Channel name is reserved or in use.", "channel_exists")
    if not channel:
        if workspace.channels.filter(archived_at=None).count() >= 30:
            raise Conflict("Active channel limit reached.", "channel_limit")
        channel = workspace.channels.create(created_by=actor, **fields)
        action = Action.CHANNEL_CREATED
    elif archive:
        channel.archived_at = timezone.now()
        channel.save()
        action = Action.CHANNEL_ARCHIVED
    else:
        renamed = "name" in fields and fields["name"] != channel.name
        for key, value in fields.items():
            setattr(channel, key, value)
        channel.save()
        action = Action.CHANNEL_RENAMED if renamed else None
    if action:
        record_event(workspace, actor, action, channel_id=channel.pk, name=channel.name)
    return channels(actor, workspace_id).get(pk=channel.pk)


@transaction.atomic
def mark_read(actor, workspace_id, channel_id, last_read_sequence):
    workspace, _ = lock_workspace(actor, workspace_id)
    channel = get_object_or_404(workspace.channels.select_for_update(), pk=channel_id)
    if last_read_sequence > channel.last_sequence:
        raise ValidationError({"last_read_sequence": ["Cannot read beyond the latest message."]})
    state, _ = ChannelReadState.objects.select_for_update().get_or_create(channel=channel, user=actor)
    # Older tabs cannot move the shared cursor backwards.
    if last_read_sequence > state.last_read_sequence:
        state.last_read_sequence = last_read_sequence
        state.save()
    return channels(actor, workspace_id).get(pk=channel_id)


def messages(member, channel_id):
    # Scope task links independently for each viewer without issuing a query per message.
    allowed = visible_tasks(member).filter(pk=OuterRef("task_ref_id"))
    mentions = MessageMention.objects.select_related("user").order_by("user_id")
    return ChatMessage.objects.filter(channel_id=channel_id, channel__workspace_id=member.workspace_id).annotate(
        can_view_task=Exists(allowed)).select_related("sender", "task_ref").prefetch_related(
            Prefetch("mentions", queryset=mentions))


def message(actor, workspace_id, channel_id, message_id):
    member = current_membership(actor, workspace_id)
    row = get_object_or_404(messages(member, channel_id), pk=message_id)
    return MessageOutput(row, context={"uid": actor.pk}).data


def history(actor, workspace_id, channel_id, limit, before_sequence=None, after_sequence=None):
    if before_sequence is not None and after_sequence is not None:
        raise ValidationError({"sequence": ["Choose either before or after."]})
    member = current_membership(actor, workspace_id)
    channel = get_object_or_404(ChatChannel, workspace_id=workspace_id, pk=channel_id)
    rows = messages(member, channel_id).filter(sequence__lte=channel.last_sequence)
    if before_sequence is not None:
        rows = rows.filter(sequence__lt=before_sequence)
    forward = after_sequence is not None
    if forward:
        rows = rows.filter(sequence__gt=after_sequence)
    page = list(rows.order_by("sequence" if forward else "-sequence")[:limit+1])
    more = len(page) > limit
    cursor = page[limit-1].sequence if more else None
    return dict(results=MessageOutput(page[:limit], many=True, context={"uid": actor.pk}).data,
                next_before_sequence=None if forward else cursor, next_after_sequence=cursor if forward else None,
                has_more=more, high_water_sequence=channel.last_sequence)


def send(actor, workspace_id, channel_id, data):
    # REST and sockets share validation, rate budgets, persistence and idempotency.
    limits.limit(f"send:{actor.pk}", 30, 60)
    limits.limit(f"burst:{actor.pk}:{channel_id}", 5, 5)
    form = SendInput(data=data)
    form.is_valid(raise_exception=True)
    pk, created = persist(actor, workspace_id, channel_id, **form.validated_data)
    return message(actor, workspace_id, channel_id, pk), created


@transaction.atomic
def persist(actor, workspace_id, channel_id, client_message_id, body, mentioned_user_ids, task_ref_id=None):
    workspace, member = lock_workspace(actor, workspace_id)
    channel = get_object_or_404(workspace.channels.select_for_update(), pk=channel_id)
    prior = channel.messages.filter(sender=actor, client_message_id=client_message_id).first()
    if prior:
        ids = sorted(prior.mentions.values_list("user_id", flat=True))
        if (prior.body, prior.task_ref_id, ids) != (body, task_ref_id, mentioned_user_ids):
            raise Conflict("Message ID already used with different content.", "idempotency_conflict")
        return prior.pk, False
    if channel.archived_at:
        raise Conflict("Channel is archived.", "channel_archived")
    if task_ref_id is not None:
        get_object_or_404(visible_tasks(member), pk=task_ref_id)
    if workspace.memberships.filter(user_id__in=mentioned_user_ids, user__is_active=True).count() != len(mentioned_user_ids):
        raise ValidationError({"mentioned_user_ids": ["Choose active workspace members."]})
    # The locked counter and the immutable message roll back together, leaving no gaps.
    channel.last_sequence += 1
    channel.save(update_fields=["last_sequence"])
    row = channel.messages.create(sender=actor, client_message_id=client_message_id, body=body,
                                  task_ref_id=task_ref_id, sequence=channel.last_sequence)
    if mentioned_user_ids:
        MessageMention.objects.bulk_create([MessageMention(message=row, user_id=uid) for uid in mentioned_user_ids])
        emit("CHAT_MENTIONED", workspace, actor, "MESSAGE", row.pk, mentioned_user_ids,
             mutation=row.pk, channel_id=channel.pk)
    live.message_created(workspace.pk, channel.pk, row.pk)
    return row.pk, True
