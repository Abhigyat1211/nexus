from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from activity.models import Action
from activity.services import record_event
from events.services import emit
from tasks.services import locked_task
from .models import TaskComment, CommentMention


def eligible_users(task):
    return task.workspace.memberships.filter(user__is_active=True).filter(
        Q(role="ADMIN") | Q(user_id=task.assigned_to_id) | Q(user_id__in=task.collaborators.values("user_id"))
    ).values("user_id")


def comments(task):
    # Resolve visibility again at read time. A mentioned person may have left the task.
    mentions = CommentMention.objects.filter(user_id__in=eligible_users(task)).select_related("user")
    return task.comments.select_related("author").prefetch_related(
        Prefetch("mentions", queryset=mentions.order_by("user_id"), to_attr="visible_mentions")
    ).order_by("-created_at", "-id")


def write(actor, workspace_id, task_id, *, body=None, mentioned_user_ids=None, comment_id=None, delete=False):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        if comment_id is None:
            row = TaskComment(task=task, author=actor)
            action = Action.COMMENT_CREATED
        else:
            row = get_object_or_404(task.comments.select_for_update(), pk=comment_id, deleted_at=None)
            if actor.pk != row.author_id and not (delete and caller.role == "ADMIN"):
                raise PermissionDenied("Only the author may edit. Admins may moderate by deleting.")
            action = Action.COMMENT_EDITED
        if delete:
            row.deleted_at, row.deleted_by, row.body = timezone.now(), actor, ""
            row.save()
            row.mentions.all().delete()
            record_event(workspace, actor, Action.COMMENT_DELETED, task=task, comment_id=row.pk)
            return
        if not isinstance(body, str) or not 1 <= len(body.strip()) <= 4000:
            raise ValidationError({"body": ["Enter 1 to 4000 characters."]})
        old = set(row.mentions.values_list("user_id", flat=True)) if row.pk else set()
        desired = old if mentioned_user_ids is None else set(mentioned_user_ids)
        if mentioned_user_ids is not None and (
            len(desired) > 10 or len(desired) != len(mentioned_user_ids)
            or eligible_users(task).filter(user_id__in=desired).count() != len(desired)
        ):
            raise ValidationError({"mentioned_user_ids": ["Choose up to ten distinct users with task access."]})
        if row.pk and row.body == body.strip() and desired == old:
            return comments(task).get(pk=row.pk)
        if row.pk:
            row.edited_at = timezone.now()
        row.body = body.strip()
        row.save()
        row.mentions.filter(user_id__in=old - desired).delete()
        for uid in sorted(desired - old):
            mention = CommentMention.objects.create(comment=row, user_id=uid)
            emit("COMMENT_MENTIONED", workspace, actor, "COMMENT", row.pk, [uid],
                 mutation=mention.pk, task_id=task.pk)
        record_event(workspace, actor, action, task=task, comment_id=row.pk)
        return comments(task).get(pk=row.pk)
