from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from accounts.serializers import PublicUserSerializer
from common.serializers import StrictInput
from .dates import business_today, is_overdue
from .models import Priority, Submission, Task
from .selectors import attempts


class DeadlineField(serializers.DateField):
    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if data != value.isoformat():
            raise serializers.ValidationError("Use YYYY-MM-DD.")
        return value


class TaskCreate(StrictInput):
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True)
    assigned_to = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    deadline = DeadlineField()
    priority = serializers.ChoiceField(choices=Priority.choices, required=False)


class TaskPatch(TaskCreate):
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
    notes = serializers.CharField()


class ApproveInput(StrictInput):
    submission_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    feedback = serializers.CharField(required=False, allow_blank=True)


class RejectInput(ApproveInput):
    feedback = serializers.CharField()


class SubmissionOutput(serializers.ModelSerializer):
    submitted_by = PublicUserSerializer()
    reviewed_by = PublicUserSerializer(allow_null=True)

    class Meta:
        model = Submission
        fields = ("id", "task", "attempt_number", "submitted_by", "notes", "decision",
                  "feedback", "reviewed_by", "submitted_at", "reviewed_at")


class TaskRow(serializers.ModelSerializer):
    created_by = PublicUserSerializer()
    assigned_to = PublicUserSerializer()
    is_overdue = serializers.SerializerMethodField()

    def get_is_overdue(self, task) -> bool:
        return is_overdue(task, self.context.get("today") or business_today())

    class Meta:
        model = Task
        fields = ("id", "workspace", "title", "description", "created_by", "assigned_to",
                  "priority", "status", "deadline", "is_overdue", "submission_version",
                  "created_at", "updated_at", "approved_at")


class TaskDetailOutput(TaskRow):
    current_submission = serializers.SerializerMethodField()

    @extend_schema_field(SubmissionOutput(allow_null=True))
    def get_current_submission(self, task):
        if not task.submission_version:
            return None
        # Resolve one attempt by the indexed pair. Lists never load attempt history.
        attempt = getattr(task, "current_submission", None)
        if attempt is None:
            attempt = attempts(task).get(attempt_number=task.submission_version)
        return SubmissionOutput(attempt).data

    class Meta(TaskRow.Meta):
        fields = TaskRow.Meta.fields + ("progress_notes", "current_submission")


class WorkflowOutput(serializers.Serializer):
    task = TaskDetailOutput()
    submission = SubmissionOutput()
