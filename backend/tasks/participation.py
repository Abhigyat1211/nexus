from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from activity.models import Action
from activity.services import record_event
from events.services import emit
from .models import SubmissionParticipant, TaskCollaborator, TaskContributor


def current_ids(task):
    return set(task.collaborators.values_list("user_id", flat=True))


def remember(task, uid, role):
    TaskContributor.objects.get_or_create(
        task=task, user_id=uid, defaults={"first_role": role, "first_participated_at": timezone.now()}
    )


def replace_people(workspace, actor, task, user_ids):
    # Caller holds the workspace and task locks. Preserve timestamps for unchanged rows.
    desired = set(user_ids)
    if len(desired) != len(user_ids) or task.assigned_to_id in desired or len(desired) > settings.MAX_COLLABORATORS:
        raise ValidationError({"user_ids": ["Use unique collaborators other than the owner within the limit."]})
    if workspace.memberships.filter(user_id__in=desired, user__is_active=True).count() != len(desired):
        raise ValidationError({"user_ids": ["Select active members of this workspace."]})
    previous = current_ids(task)
    if previous == desired:
        return
    task.collaborators.filter(user_id__in=previous - desired).delete()
    for uid in sorted(desired - previous):
        row = TaskCollaborator.objects.create(task=task, user_id=uid, added_by=actor)
        remember(task, uid, "COLLABORATOR")
        emit("COLLABORATOR_ADDED", workspace, actor, "TASK", task.pk, [uid], mutation=row.pk)
    audit_people(workspace, actor, task, previous, desired)


def audit_people(workspace, actor, task, previous, desired):
    record_event(workspace, actor, Action.COLLABORATORS_UPDATED, task=task,
                 before=sorted(previous), after=sorted(desired))


def snapshot(task, attempt, contributors, uploaders):
    # Freeze roles per attempt so a later reassignment cannot rewrite earlier reviews.
    current = current_ids(task)
    SubmissionParticipant.objects.bulk_create([
        SubmissionParticipant(submission=attempt, user_id=uid, participant_type=(
            "OWNER" if uid == task.assigned_to_id else "COLLABORATOR" if uid in current else
            "ATTACHMENT_UPLOADER" if uid in uploaders else "FORMER_CONTRIBUTOR"
        )) for uid in sorted(contributors)
    ])
