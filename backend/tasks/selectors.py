from django.db.models.functions import Coalesce
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.shortcuts import get_object_or_404

from common.errors import Conflict
from attachments.models import SubmissionAttachment
from workspaces.models import Role
from workspaces.selectors import current_membership
from .dependencies import unmet
from .models import Decision, Status, Submission, SubmissionParticipant, Task, TaskCollaborator, TaskContributor


def collaborating(user_id):
    # EXISTS avoids duplicate rows and keeps nullable joins out of FOR UPDATE queries.
    return Exists(TaskCollaborator.objects.filter(task_id=OuterRef("pk"), user_id=user_id))


def participating(user_id):
    return Q(assigned_to_id=user_id) | Q(collaborating(user_id))


def visible_tasks(membership):
    rows = Task.objects.filter(workspace_id=membership.workspace_id, deleted_at=None)
    return rows if membership.role == Role.ADMIN else rows.filter(participating(membership.user_id))


def task_list(actor, workspace_id):
    return task_rows(current_membership(actor, workspace_id))


def task_rows(membership):
    counts = unmet().values("task_id").annotate(n=Count("pk")).values("n")
    rows = visible_tasks(membership).annotate(is_blocked=Exists(unmet()),
                                              unmet_prerequisite_count=Coalesce(counts, 0))
    # A queue page needs one pending attempt per task, without loading every attempt or file.
    pending = Submission.objects.filter(task_id=OuterRef("pk"), decision=Decision.PENDING,
                                        attempt_number=OuterRef("submission_version"))
    files = pending.values("pk").annotate(n=Count("file_links")).values("n")
    eligible = pending.exclude(submitted_by_id=membership.user_id).exclude(participants__user_id=membership.user_id)
    if membership.role != Role.ADMIN:
        eligible = eligible.none()
    prior = TaskContributor.objects.filter(task_id=OuterRef("pk"), user_id=membership.user_id)
    rows = rows.annotate(pending_attachment_count=Coalesce(files, 0),
                         reviewer_eligible=Exists(eligible) & ~Exists(prior))
    return rows.select_related("assigned_to", "created_by").prefetch_related(
        Prefetch("collaborators", queryset=TaskCollaborator.objects.select_related("user").order_by("user_id"))
    ).order_by("-created_at", "-id")


def task_detail(actor, workspace_id, task_id):
    membership = current_membership(actor, workspace_id)
    task = get_object_or_404(task_rows(membership), pk=task_id)
    task.viewer = membership
    return task


def attempts(task):
    return task.submissions.select_related("submitted_by", "reviewed_by").prefetch_related(
        Prefetch("file_links", queryset=SubmissionAttachment.objects.select_related("attachment__uploaded_by").order_by("id")),
        Prefetch("participants", queryset=SubmissionParticipant.objects.select_related("user").order_by("user_id"))
    ).order_by("-attempt_number", "-id")


def check_membership_change(workspace, member, *, removing):
    # Workspace lock serializes eligibility changes, including concurrent submissions.
    tasks = workspace.tasks.filter(deleted_at=None)
    active = tasks.filter(participating(member.user_id)).exclude(status=Status.APPROVED)
    if removing and active.select_for_update().order_by("pk").first():
        raise Conflict("Resolve active tasks or remove participation first.", "active_assignments")
    if member.role != Role.ADMIN:
        return
    remaining = set(workspace.memberships.filter(role=Role.ADMIN, user__is_active=True).exclude(
        pk=member.pk).values_list("user_id", flat=True))
    # Two remaining admins may BOTH be former contributors. Check each pending roster.
    pending = tasks.filter(status=Status.SUBMITTED).select_for_update().order_by("pk")
    attempts = Submission.objects.filter(task__workspace=workspace, task__deleted_at=None,
                                          decision=Decision.PENDING).select_for_update().order_by("pk")
    excluded = {t.pk: {c.user_id for c in t.contributors.all()} | {t.assigned_to_id}
                for t in pending.prefetch_related("contributors")}
    for attempt in attempts.prefetch_related("participants"):
        contributors = excluded.get(attempt.task_id, set()) | {p.user_id for p in attempt.participants.all()}
        if not remaining - contributors - {attempt.submitted_by_id}:
            raise Conflict("A pending submission needs an independent admin.", "orphan_review")
