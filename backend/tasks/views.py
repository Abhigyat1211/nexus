from drf_spectacular.utils import extend_schema
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from common.serializers import StrictInput
from common.throttles import ScopedThrottle, GeneralThrottle
from workspaces.selectors import current_membership, require_admin
from . import selectors, services
from .dates import business_today
from .filters import TaskFilters
from .models import Decision, Submission, Task
from .serializers import (
    ApproveInput, RejectInput, SubmissionOutput, SubmitInput, TaskCreate,
    TaskDetailOutput, TaskPatch, TaskRow, WorkflowOutput,
)


def validated(schema, request):
    data = schema(data=request.data)
    data.is_valid(raise_exception=True)
    return data.validated_data


class TaskList(ListAPIView):
    query_fields = TaskFilters.base_filters
    parser_classes = [JSONParser]
    serializer_class = TaskRow
    queryset = Task.objects.none()

    def get_queryset(self):
        membership = current_membership(self.request.user, self.kwargs["workspace_id"])
        self.today = business_today()
        rows = selectors.task_rows(membership)
        return TaskFilters(self.request.query_params, rows, membership, self.today).results()

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "today": getattr(self, "today", None)}

    @extend_schema(request=TaskCreate, responses={201: TaskDetailOutput})
    def post(self, request, workspace_id):
        require_admin(current_membership(request.user, workspace_id))
        task = services.create_task(request.user, workspace_id, **validated(TaskCreate, request))
        return Response(TaskDetailOutput(task).data, status=201)


class ScopedTaskView(GenericAPIView):
    parser_classes = [JSONParser]
    serializer_class = TaskDetailOutput

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        # Hide foreign IDs before parsing payloads. Services re-read under lock.
        self.task = selectors.task_detail(request.user, **kwargs)


class TaskDetail(ScopedTaskView):
    def get(self, request, **kwargs):
        return Response(TaskDetailOutput(self.task).data)

    @extend_schema(request=TaskPatch, responses=TaskDetailOutput)
    def patch(self, request, **kwargs):
        task = services.update_task(request.user, **kwargs, **validated(TaskPatch, request))
        return Response(TaskDetailOutput(task).data)

    @extend_schema(responses={204: None})
    def delete(self, request, **kwargs):
        validated(StrictInput, request)
        services.delete_task(request.user, **kwargs)
        return Response(status=204)


class WorkflowView(ScopedTaskView):
    # ScopedRateThrottle uses the authenticated user for this shared action quota.
    throttle_classes = [GeneralThrottle, ScopedThrottle]
    throttle_scope = "workflow"


class Start(WorkflowView):
    @extend_schema(request=None, responses=TaskDetailOutput)
    def post(self, request, **kwargs):
        validated(StrictInput, request)
        task = services.start_task(request.user, **kwargs)
        return Response(TaskDetailOutput(task).data)


def workflow_response(result, status=200):
    task, attempt = result
    return Response(WorkflowOutput({"task": task, "submission": attempt}).data, status=status)


class Submit(WorkflowView):
    @extend_schema(request=SubmitInput, responses={201: WorkflowOutput})
    def post(self, request, **kwargs):
        result = services.submit_task(request.user, **kwargs, **validated(SubmitInput, request))
        return workflow_response(result, 201)


class Approve(WorkflowView):
    @extend_schema(request=ApproveInput, responses=WorkflowOutput)
    def post(self, request, **kwargs):
        result = services.review_task(request.user, **kwargs, decision=Decision.APPROVED,
                                      **validated(ApproveInput, request))
        return workflow_response(result)


class Reject(WorkflowView):
    @extend_schema(request=RejectInput, responses=WorkflowOutput)
    def post(self, request, **kwargs):
        result = services.review_task(request.user, **kwargs, decision=Decision.REJECTED,
                                      **validated(RejectInput, request))
        return workflow_response(result)


class SubmissionHistory(ListAPIView):
    serializer_class = SubmissionOutput
    queryset = Submission.objects.none()

    def get_queryset(self):
        task = selectors.task_detail(self.request.user, **self.kwargs)
        return selectors.attempts(task)
