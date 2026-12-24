"""Resolve event-time candidates using current permissions, inside the workspace lock."""
from tasks.dates import business_today
from tasks.dependencies import unmet
from tasks.models import Decision, Status
from workspaces.models import Role
from .models import Category, EventType as E, Notification, NotificationPreference
from .reminders import window

OPTIONAL = {
    E.COMMENT_MENTIONED: Category.MENTIONS,
    E.CHAT_MENTIONED: Category.MENTIONS,
    E.DEADLINE_APPROACHING: Category.DEADLINE_REMINDERS,
    E.TASK_OVERDUE: Category.OVERDUE_REMINDERS,
}


def materialize(workspace, event):
    kind, payload = event.event_type, event.payload
    if event.schema_version != 1 or kind not in E.values:
        raise ValueError("Unsupported event")
    candidates = set(payload["candidate_ids"])
    candidates.discard(payload.get("actor_id"))
    if kind in OPTIONAL:
        candidates.difference_update(NotificationPreference.objects.filter(
            user_id__in=candidates, category=OPTIONAL[kind], enabled=False).values_list("user_id", flat=True))
    members = workspace.memberships.filter(user__is_active=True, user_id__in=candidates)
    task = comment = channel = None
    if kind == E.CHAT_MENTIONED:
        channel = workspace.channels.filter(pk=payload["channel_id"]).first()
        if not channel:
            return []
        recipients = set(members.filter(user__messagemention__message_id=event.aggregate_id,
                                        user__messagemention__message__channel=channel).values_list("user_id", flat=True))
        target, pk = "CHANNEL", channel.pk
    elif kind == E.MEMBER_ADDED:
        recipients = set(members.filter(pk=event.aggregate_id).values_list("user_id", flat=True))
        target, pk = "WORKSPACE", workspace.pk
    else:
        task_id = payload["task_id"] if kind == E.COMMENT_MENTIONED else event.aggregate_id
        task = workspace.tasks.filter(pk=task_id, deleted_at=None).first()
        if not task:
            return []
        target, pk = "TASK", task.pk
        roles = dict(members.values_list("user_id", "role"))
        admins = {uid for uid, role in roles.items() if role == Role.ADMIN}
        team = {task.assigned_to_id, *task.collaborators.values_list("user_id", flat=True)}
        recipients = team.intersection(roles)
        if kind in (E.TASK_ASSIGNED, E.OWNER_CHANGED, E.TASK_UNBLOCKED):
            recipients.intersection_update({task.assigned_to_id})
            if kind == E.TASK_UNBLOCKED and (task.status != Status.TODO or unmet(task.pk).exists()):
                return []
        elif kind == E.COLLABORATOR_ADDED:
            recipients.discard(task.assigned_to_id)
        elif kind in (E.TASK_SUBMITTED, E.TASK_APPROVED, E.TASK_REJECTED):
            attempt = task.submissions.filter(pk=payload["submission_id"]).first()
            if not attempt:
                return []
            if kind == E.TASK_SUBMITTED:
                if (task.status != Status.SUBMITTED or attempt.decision != Decision.PENDING
                        or attempt.attempt_number != task.submission_version):
                    return []
                recipients = admins - team - {attempt.submitted_by_id}
                recipients.difference_update(task.contributors.values_list("user_id", flat=True))
                recipients.difference_update(attempt.participants.values_list("user_id", flat=True))
            elif attempt.decision != kind.removeprefix("TASK_"):
                return []
        elif kind == E.COMMENT_MENTIONED:
            comment = task.comments.filter(pk=event.aggregate_id, deleted_at=None).first()
            if not comment:
                return []
            target, pk = "COMMENT", comment.pk
            recipients = (recipients | admins).intersection(comment.mentions.filter(
                pk=event.event_key.rsplit(":", 1)[-1]).values_list("user_id", flat=True))
        elif kind in (E.DEADLINE_APPROACHING, E.TASK_OVERDUE):
            if (task.status == Status.APPROVED or task.deadline.isoformat() != payload["deadline"]
                    or window(task.deadline, business_today()) != payload["period"]):
                return []
            if kind == E.TASK_OVERDUE:
                recipients.update(admins)
        else:
            raise ValueError("Unknown delivery policy")
    rows = [Notification(workspace=workspace, recipient_id=uid, event=event, notification_type=kind,
                         task=task, comment=comment, channel=channel, target_type=target, target_id=str(pk))
            for uid in sorted(recipients)]
    return Notification.objects.bulk_create(rows)
