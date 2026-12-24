from contextlib import contextmanager
from datetime import date

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from activity.models import Action
from attachments.linking import link, selected_files
from activity.services import record_event
from events.services import emit
from .participation import audit_people, current_ids, remember, replace_people, snapshot
from common.errors import Conflict
from dashboard.invalidation import invalidate_after_commit
from workspaces.models import Role
from workspaces.selectors import require_admin
from workspaces.services import lock_workspace
from .models import Decision, Priority, Status, Submission, Task
from .selectors import visible_tasks
from . import dependencies


@contextmanager
def locked_task(actor, workspace_id, task_id):
    try:
        with transaction.atomic():
            workspace, caller = lock_workspace(actor, workspace_id)
            # No joins on the locked query. Membership and state are fresh after waiting.
            task = get_object_or_404(visible_tasks(caller).select_for_update(), pk=task_id)
            yield workspace, caller, task
    except IntegrityError as exc:
        # A uniqueness race must roll back before the API translates it to a conflict.
        constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
        if constraint in {"submission_attempt_unique", "submission_one_pending", "submission_one_approved"}:
            raise Conflict("Submission state changed. Reload the task.", "submission_conflict") from exc
        raise


def require_assignee(actor, task):
    if actor.pk != task.assigned_to_id:
        raise PermissionDenied("Only the current assignee can do this.", "assignee_required")


def require_status(task, *allowed):
    if task.status not in allowed:
        raise Conflict("Action unavailable in the current task state.", "invalid_task_state")


def check_assignee(workspace, user_id):
    if not workspace.memberships.filter(user_id=user_id, user__is_active=True).exists():
        raise ValidationError({"assigned_to": ["Select an active workspace member."]})


@transaction.atomic
def create_task(actor, workspace_id, *, title, assigned_to, deadline, description="", priority=Priority.MEDIUM,
                collaborator_ids=(), prerequisite_ids=()):
    workspace, caller = lock_workspace(actor, workspace_id)
    require_admin(caller)
    check_assignee(workspace, assigned_to)
    task = Task.objects.create(workspace=workspace, created_by=actor, assigned_to_id=assigned_to,
                               title=title, deadline=deadline, description=description, priority=priority)
    record_event(workspace, actor, Action.TASK_CREATED, task=task, to_status=task.status,
                 priority=priority, deadline=task.deadline.isoformat())
    record_event(workspace, actor, Action.TASK_ASSIGNED, task=task, from_user_id=None, to_user_id=assigned_to)
    remember(task, assigned_to, "OWNER")
    emit("TASK_ASSIGNED", workspace, actor, "TASK", task.pk, [assigned_to], mutation="create")
    replace_people(workspace, actor, task, collaborator_ids)
    if prerequisite_ids:
        dependencies.set_prerequisites(workspace, actor, task, prerequisite_ids)
    else:
        invalidate_after_commit(workspace_id, assigned_to, *collaborator_ids)
    return task


def update_task(actor, workspace_id, task_id, *, title=None, description=None, priority=None,
                deadline=None, assigned_to=None, progress_notes=None):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        fields = {"title": title, "description": description, "priority": priority, "deadline": deadline}
        if assigned_to is not None or any(value is not None for value in fields.values()):
            require_admin(caller)
        if progress_notes is not None:
            if assigned_to is not None:
                raise ValidationError({"progress_notes": ["Send reassignment separately."]})
            require_assignee(actor, task)
            require_status(task, Status.IN_PROGRESS)
        require_status(task, Status.TODO, Status.IN_PROGRESS)

        changes = {}
        for field, value in fields.items():
            old = getattr(task, field)
            if value is not None and old != value:
                changes[field] = {"from": str(old), "to": str(value)} if isinstance(value, date) else {
                    "from": old, "to": value,
                }
                setattr(task, field, value)
        if progress_notes is not None and task.progress_notes != progress_notes:
            task.progress_notes = progress_notes
            changes["progress_notes"] = {"updated": True}

        previous = task.assigned_to_id
        if assigned_to is not None:
            check_assignee(workspace, assigned_to)
            task.assigned_to_id = assigned_to
        reassigned = task.assigned_to_id != previous
        if reassigned:
            task.progress_notes = ""
            people = current_ids(task)
            if assigned_to in people:
                task.collaborators.filter(user_id=assigned_to).delete()
                audit_people(workspace, actor, task, people, people - {assigned_to})
            remember(task, assigned_to, "OWNER")
        if reassigned or changes:
            task.save()
            if reassigned:
                change = record_event(workspace, actor, Action.TASK_ASSIGNED, task=task, from_user_id=previous,
                                      to_user_id=assigned_to, progress_notes_cleared=True)
                emit("OWNER_CHANGED", workspace, actor, "TASK", task.pk, [assigned_to], mutation=change.pk)
            if changes:
                record_event(workspace, actor, Action.TASK_UPDATED, task=task, changes=changes)
            invalidate_after_commit(workspace_id, previous, task.assigned_to_id, *current_ids(task))
        return task


def replace_collaborators(actor, workspace_id, task_id, *, user_ids):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        require_admin(caller)
        require_status(task, Status.TODO, Status.IN_PROGRESS)
        previous = current_ids(task)
        replace_people(workspace, actor, task, user_ids)
        if previous != set(user_ids):
            invalidate_after_commit(workspace_id, task.assigned_to_id, *previous, *user_ids)
        return list(task.collaborators.select_related("user").order_by("user_id"))


def replace_dependencies(actor, workspace_id, task_id, *, prerequisite_ids):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        require_admin(caller)
        dependencies.set_prerequisites(workspace, actor, task, prerequisite_ids)


def delete_task(actor, workspace_id, task_id):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        require_admin(caller)
        require_status(task, Status.TODO, Status.IN_PROGRESS, Status.APPROVED)
        if dependencies.has_dependents(task):
            raise Conflict("Remove active dependents first.", "task_has_dependents")
        task.deleted_at = timezone.now()
        task.save(update_fields=["deleted_at", "updated_at"])
        record_event(workspace, actor, Action.TASK_DELETED, task=task, status=task.status)
        invalidate_after_commit(workspace_id, task.assigned_to_id, *current_ids(task))


def _transition(workspace, actor, task, status, action, attempt=None):
    previous = task.status
    task.status = status
    task.save(update_fields=["status", "submission_version", "approved_at", "updated_at"])
    details = {"from_status": previous, "to_status": status}
    if attempt:
        details.update(submission_id=attempt.pk, attempt_number=attempt.attempt_number)
        task.current_submission = attempt
    record_event(workspace, actor, action, task=task, **details)
    invalidate_after_commit(workspace.pk, task.assigned_to_id, *current_ids(task))


def start_task(actor, workspace_id, task_id):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        require_assignee(actor, task)
        require_status(task, Status.TODO)
        dependencies.require_ready(task)
        _transition(workspace, actor, task, Status.IN_PROGRESS, Action.TASK_STARTED)
        return task


def submit_task(actor, workspace_id, task_id, *, notes, attachment_ids=()):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        require_assignee(actor, task)
        require_status(task, Status.IN_PROGRESS)
        dependencies.require_ready(task)
        if not notes.strip():
            raise ValidationError({"notes": ["Submission notes are required."]})
        reviewers = workspace.memberships.filter(role=Role.ADMIN, user__is_active=True)
        contributors = set(task.contributors.values_list("user_id", flat=True)) | {actor.pk} | current_ids(task)
        files = selected_files(task, attachment_ids, caller)
        uploaders = {row.uploaded_by_id for row in files}
        contributors.update(uploaders)
        eligible = list(reviewers.exclude(user_id__in=contributors).values_list("user_id", flat=True))
        if not eligible:
            raise Conflict("An independent active admin is required to review.", "no_independent_reviewer")
        # The locked task owns the counter. Earlier attempts are never reused.
        task.submission_version += 1
        attempt = Submission.objects.create(task=task, submitted_by=actor, notes=notes.strip(),
                                            attempt_number=task.submission_version)
        link(attempt, files)
        snapshot(task, attempt, contributors, uploaders)
        emit("TASK_SUBMITTED", workspace, actor, "TASK", task.pk, eligible,
             mutation=attempt.pk, submission_id=attempt.pk)
        _transition(workspace, actor, task, Status.SUBMITTED, Action.TASK_SUBMITTED, attempt)
        return task, attempt


def review_task(actor, workspace_id, task_id, *, submission_id, decision, feedback=""):
    with locked_task(actor, workspace_id, task_id) as (workspace, caller, task):
        attempt = get_object_or_404(
            Submission.objects.select_for_update(), task=task, pk=submission_id,
        )
        require_admin(caller)
        if attempt.submitted_by_id == actor.pk:
            raise PermissionDenied("You cannot review your own submission.", "self_review")
        if task.contributors.filter(user=actor).exists() or attempt.participants.filter(user=actor).exists():
            raise PermissionDenied("Contributors cannot review this task.", "contributor_review")
        # A task can be SUBMITTED again after rejection. Match the exact attempt.
        if (task.status != Status.SUBMITTED or attempt.decision != Decision.PENDING
                or task.submission_version != attempt.attempt_number):
            raise Conflict("This submission is no longer pending.", "submission_already_reviewed")
        if decision not in (Decision.APPROVED, Decision.REJECTED):
            raise ValueError("Unsupported review decision.")
        if decision == Decision.REJECTED and not feedback.strip():
            raise ValidationError({"feedback": ["Rejection feedback is required."]})

        attempt.decision = decision
        attempt.reviewed_by = actor
        attempt.reviewed_at = timezone.now()
        attempt.feedback = feedback.strip()
        attempt.save(update_fields=["decision", "reviewed_by", "reviewed_at", "feedback"])
        emit("TASK_" + decision, workspace, actor, "TASK", task.pk,
             {task.assigned_to_id} | current_ids(task), mutation=attempt.pk, submission_id=attempt.pk)
        if decision == Decision.APPROVED:
            task.approved_at = attempt.reviewed_at
            _transition(workspace, actor, task, Status.APPROVED, Action.TASK_APPROVED, attempt)
            dependencies.release_dependents(workspace, actor, task)
        else:
            _transition(workspace, actor, task, Status.IN_PROGRESS, Action.TASK_REJECTED, attempt)
        return task, attempt
