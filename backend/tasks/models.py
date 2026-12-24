from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Status(models.TextChoices):
    TODO = "TODO"
    IN_PROGRESS = "IN_PROGRESS"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"


class Priority(models.TextChoices):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class Decision(models.TextChoices):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Task(models.Model):
    workspace = models.ForeignKey("workspaces.Workspace", on_delete=models.CASCADE, related_name="tasks")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_tasks")
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="assigned_tasks")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    progress_notes = models.TextField(blank=True)
    priority = models.CharField(max_length=6, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.TODO)
    deadline = models.DateField()
    submission_version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(status__in=Status.values), name="task_status_valid"),
            models.CheckConstraint(condition=Q(priority__in=Priority.values), name="task_priority_valid"),
            models.CheckConstraint(condition=Q(submission_version__gte=0), name="task_version_nonnegative"),
            models.CheckConstraint(
                condition=Q(status=Status.APPROVED, approved_at__isnull=False)
                | (~Q(status=Status.APPROVED) & Q(approved_at__isnull=True)),
                name="task_approval_consistent",
            ),
        ]
        # Partial indexes match the non-deleted rows used by every task read.
        indexes = [
            models.Index(fields=["workspace", "status"], condition=Q(deleted_at=None), name="task_ws_status"),
            models.Index(fields=["workspace", "deadline"], condition=Q(deleted_at=None), name="task_ws_deadline"),
            models.Index(fields=["workspace", "assigned_to"], condition=Q(deleted_at=None), name="task_ws_assignee"),
            models.Index(fields=["workspace", "-created_at", "-id"], condition=Q(deleted_at=None), name="task_ws_recent"),
        ]


class TaskDependency(models.Model):
    # A row points from the dependent back to its prerequisite.
    task = models.ForeignKey(Task, related_name="requirements", on_delete=models.PROTECT, db_index=False)
    depends_on = models.ForeignKey(Task, related_name="downstream", on_delete=models.PROTECT, db_index=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "depends_on"], name="dependency_unique"),
            models.CheckConstraint(condition=~models.Q(task=models.F("depends_on")), name="dependency_not_self"),
        ]
        indexes = [models.Index(fields=["depends_on", "task"], name="dependency_reverse")]


class Submission(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="submissions", db_index=False)
    attempt_number = models.PositiveIntegerField()
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="submissions")
    notes = models.TextField()
    decision = models.CharField(max_length=8, choices=Decision.choices, default=Decision.PENDING)
    feedback = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                    related_name="reviewed_submissions", null=True, blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "attempt_number"], name="submission_attempt_unique"),
            models.UniqueConstraint(fields=["task"], condition=Q(decision=Decision.PENDING), name="submission_one_pending"),
            models.UniqueConstraint(fields=["task"], condition=Q(decision=Decision.APPROVED), name="submission_one_approved"),
            models.CheckConstraint(condition=Q(attempt_number__gte=1), name="submission_attempt_positive"),
            models.CheckConstraint(condition=Q(decision__in=Decision.values), name="submission_decision_valid"),
            models.CheckConstraint(condition=~Q(notes__regex=r"^\s*$"), name="submission_notes_required"),
            models.CheckConstraint(
                condition=Q(decision=Decision.PENDING, reviewed_by=None, reviewed_at=None)
                | Q(decision__in=[Decision.APPROVED, Decision.REJECTED],
                    reviewed_by__isnull=False, reviewed_at__isnull=False),
                name="submission_review_consistent",
            ),
            models.CheckConstraint(condition=~Q(reviewed_by=F("submitted_by")), name="submission_no_self_review"),
            models.CheckConstraint(
                condition=~Q(decision=Decision.REJECTED, feedback__regex=r"^\s*$"),
                name="submission_rejection_feedback",
            ),
        ]


class TaskCollaborator(models.Model):
    task = models.ForeignKey(Task, related_name="collaborators", on_delete=models.CASCADE, db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, db_index=False)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.PROTECT)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task", "user"], name="task_collaborator_unique")]
        indexes = [models.Index(fields=["user", "task"], name="collaborator_tasks")]


class TaskContributor(models.Model):
    # Append-only history survives reassignment and removal from the current roster.
    task = models.ForeignKey(Task, related_name="contributors", on_delete=models.CASCADE, db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    first_participated_at = models.DateTimeField()
    first_role = models.CharField(max_length=12)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "user"], name="task_contributor_unique"),
            models.CheckConstraint(condition=Q(first_role__in=["OWNER", "COLLABORATOR"]), name="contributor_role"),
        ]


class SubmissionParticipant(models.Model):
    submission = models.ForeignKey(Submission, related_name="participants", on_delete=models.CASCADE, db_index=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    participant_type = models.CharField(max_length=20)
    captured_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["submission", "user"], name="attempt_participant_unique"),
            models.CheckConstraint(condition=Q(participant_type__in=[
                "OWNER", "COLLABORATOR", "FORMER_CONTRIBUTOR", "ATTACHMENT_UPLOADER"
            ]), name="attempt_participant_type"),
        ]
