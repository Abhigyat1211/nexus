from django.conf import settings
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from accounts.serializers import PublicUserSerializer
from attachments.serializers import FileOutput
from common.serializers import StrictInput
from .dates import business_today, is_overdue
from .models import Priority, Submission, SubmissionParticipant, Task, TaskCollaborator
from .selectors import attempts
from . import graph
from .dependencies import has_dependents


class DeadlineField(serializers.DateField):
    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if data != value.isoformat():
            raise serializers.ValidationError("Use YYYY-MM-DD.")
        return value


def id_list(limit, **kwargs):
    return serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2**63 - 1),
                                 max_length=limit, **kwargs)


class CollaboratorInput(StrictInput):
    user_ids = id_list(settings.MAX_COLLABORATORS)


class CollaboratorOutput(serializers.ModelSerializer):
    user = PublicUserSerializer()

    class Meta:
        model = TaskCollaborator
        fields = ("user", "added_at")


class ParticipantOutput(serializers.ModelSerializer):
    user = PublicUserSerializer()

    class Meta:
        model = SubmissionParticipant
        fields = ("user", "participant_type")


class TaskFields(StrictInput):
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True)
    assigned_to = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    deadline = DeadlineField()
    priority = serializers.ChoiceField(choices=Priority.choices, required=False)


class DependencyInput(StrictInput):
    prerequisite_ids = id_list(settings.MAX_PREREQUISITES)


class RelatedTask(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = ("id", "title", "status", "priority")


class Prerequisites(serializers.Serializer):
    prerequisites = RelatedTask(many=True)
    hidden_unmet_count = serializers.IntegerField()
    is_blocked = serializers.BooleanField()


class DependencyOutput(Prerequisites):
    dependents = RelatedTask(many=True)
    truncated = serializers.BooleanField()


class GraphParams(serializers.Serializer):
    root_task_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    depth = serializers.IntegerField(min_value=1, max_value=5, default=2)
    limit = serializers.IntegerField(min_value=1, max_value=graph.NODE_LIMIT, default=graph.NODE_LIMIT)


class GraphNode(RelatedTask):
    hidden_unmet_count = serializers.IntegerField()
    is_blocked = serializers.BooleanField()

    class Meta(RelatedTask.Meta):
        fields = RelatedTask.Meta.fields + ("hidden_unmet_count", "is_blocked")


class GraphEdge(serializers.Serializer):
    prerequisite_id = serializers.IntegerField()
    task_id = serializers.IntegerField()


class GraphOutput(serializers.Serializer):
    scope = serializers.ChoiceField(choices=["WORKSPACE", "PERSONAL_PARTICIPATION"])
    nodes = GraphNode(many=True)
    edges = GraphEdge(many=True)
    truncated = serializers.BooleanField()


class TaskCreate(TaskFields):
    prerequisite_ids = id_list(settings.MAX_PREREQUISITES, required=False)
    collaborator_ids = id_list(settings.MAX_COLLABORATORS, required=False)


class TaskPatch(TaskFields):
    title = serializers.CharField(max_length=200, required=False)
    assigned_to = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    deadline = DeadlineField(required=False)
    progress_notes = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one field.")
        if "assigned_to" in attrs and "progress_notes" in attrs:
            raise serializers.ValidationError({"progress_notes": ["Send reassignment separately."]})
        return attrs


class SubmitInput(StrictInput):
    attachment_ids = serializers.ListField(child=serializers.UUIDField(), max_length=5, required=False)
    notes = serializers.CharField()


class ApproveInput(StrictInput):
    submission_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    feedback = serializers.CharField(required=False, allow_blank=True)


class RejectInput(ApproveInput):
    feedback = serializers.CharField()


class SubmissionOutput(serializers.ModelSerializer):
    attachments = serializers.SerializerMethodField()

    @extend_schema_field(FileOutput(many=True))
    def get_attachments(self, attempt):
        return FileOutput([item.attachment for item in attempt.file_links.all()], many=True).data

    submitted_by = PublicUserSerializer()
    reviewed_by = PublicUserSerializer(allow_null=True)
    participant_snapshot = ParticipantOutput(source="participants", many=True)
    reviewer_eligible = serializers.SerializerMethodField()

    def get_reviewer_eligible(self, attempt) -> bool:
        viewer = self.context["viewer"]
        return (viewer.role == "ADMIN" and attempt.decision == "PENDING"
                and viewer.user_id != attempt.submitted_by_id
                and not any(p.user_id == viewer.user_id for p in attempt.participants.all())
                and not self.context.get("contributor"))

    class Meta:
        model = Submission
        fields = ("id", "task", "attempt_number", "submitted_by", "notes", "decision",
                  "feedback", "reviewed_by", "submitted_at", "reviewed_at", "participant_snapshot", "reviewer_eligible", "attachments")


class TaskRow(serializers.ModelSerializer):
    pending_attachment_count = serializers.IntegerField(read_only=True)
    reviewer_eligible = serializers.BooleanField(read_only=True)
    is_blocked = serializers.BooleanField(read_only=True)
    unmet_prerequisite_count = serializers.IntegerField(read_only=True)
    created_by = PublicUserSerializer()
    assigned_to = PublicUserSerializer()
    collaborators = serializers.SerializerMethodField()
    participation_role = serializers.SerializerMethodField()

    @extend_schema_field(PublicUserSerializer(many=True))
    def get_collaborators(self, task):
        return PublicUserSerializer([row.user for row in task.collaborators.all()], many=True).data

    def get_participation_role(self, task) -> str:
        uid = self.context["request"].user.pk
        if task.assigned_to_id == uid:
            return "OWNER"
        return "COLLABORATOR" if any(c.user_id == uid for c in task.collaborators.all()) else "NONE"

    is_overdue = serializers.SerializerMethodField()

    def get_is_overdue(self, task) -> bool:
        return is_overdue(task, self.context.get("today") or business_today())

    class Meta:
        model = Task
        fields = ("id", "workspace", "title", "description", "created_by", "assigned_to",
                  "priority", "status", "deadline", "is_overdue", "submission_version",
                  "created_at", "updated_at", "approved_at", "is_blocked", "unmet_prerequisite_count",
                  "collaborators", "participation_role", "pending_attachment_count", "reviewer_eligible")


class TaskDetailOutput(TaskRow):
    dependencies = serializers.SerializerMethodField()

    @extend_schema_field(Prerequisites)
    def get_dependencies(self, task):
        return graph.summary(task, self.context["viewer"])

    allowed_actions = serializers.SerializerMethodField()

    def get_allowed_actions(self, task) -> list[str]:
        actions = ["comment"]
        if task.status == "IN_PROGRESS" and self.get_participation_role(task) != "NONE":
            actions.append("upload")
        editable = task.status in ("TODO", "IN_PROGRESS")
        if task.assigned_to_id == self.context["viewer"].user_id:
            if task.status == "TODO" and not task.is_blocked:
                actions.append("start")
            if task.status == "IN_PROGRESS":
                actions.append("save_progress")
                if not task.is_blocked and task.workspace.memberships.filter(role="ADMIN", user__is_active=True).exclude(
                    user_id__in=task.contributors.values("user_id")
                ).exists():
                    actions.append("submit")
        if self.context["viewer"].role == "ADMIN":
            if editable:
                actions.extend(["edit_metadata", "manage_collaborators"])
            if task.status == "TODO":
                actions.append("manage_dependencies")
            if task.status != "SUBMITTED":
                if not has_dependents(task):
                    actions.append("delete")
            elif not self.context["contributor"]:
                actions.append("review")
        return actions

    current_submission = serializers.SerializerMethodField()

    @extend_schema_field(SubmissionOutput(allow_null=True))
    def get_current_submission(self, task):
        if not task.submission_version:
            return None
        # Resolve one attempt by the indexed pair. Lists never load attempt history.
        attempt = getattr(task, "current_submission", None)
        if attempt is None:
            attempt = attempts(task).get(attempt_number=task.submission_version)
        return SubmissionOutput(attempt, context=self.context).data

    class Meta(TaskRow.Meta):
        fields = TaskRow.Meta.fields + ("progress_notes", "current_submission", "allowed_actions", "dependencies")


class WorkflowOutput(serializers.Serializer):
    task = TaskDetailOutput()
    submission = SubmissionOutput()
