from drf_spectacular.utils import extend_schema
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from common.serializers import StrictInput
from common.throttles import ScopedThrottle, GeneralThrottle
from workspaces.selectors import current_membership, require_admin
from rest_framework.exceptions import ValidationError
from . import selectors, services, graph
from .dates import business_today
from .filters import TaskFilters
from .models import Decision, Submission, Task
from .serializers import (
    CollaboratorInput, CollaboratorOutput, ApproveInput, RejectInput, SubmissionOutput, SubmitInput, TaskCreate,
    DependencyInput, DependencyOutput, GraphParams, GraphOutput,
    TaskDetailOutput, TaskPatch, TaskRow, WorkflowOutput,
)


def validated(schema, request):
    data = schema(data=request.data)
    data.is_valid(raise_exception=True)
    return data.validated_data


def viewer_context(request, task):
    return {"request": request, "viewer": task.viewer,
            "contributor": task.contributors.filter(user=request.user).exists()}


def detail_response(request, workspace_id, task_id, status=200, attempt=None):
    # Serialize a fresh scoped read after commit, including current participant roles.
    task = selectors.task_detail(request.user, workspace_id, task_id)
    context = viewer_context(request, task)
    if attempt:
        return Response(WorkflowOutput({"task": task, "submission": attempt}, context=context).data, status=status)
    return Response(TaskDetailOutput(task, context=context).data, status=status)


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
        return detail_response(request, workspace_id, task.pk, 201)


class ScopedTaskView(GenericAPIView):
    parser_classes = [JSONParser]
    serializer_class = TaskDetailOutput

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        # Hide foreign IDs before parsing payloads. Services re-read under lock.
        self.task = selectors.task_detail(request.user, **kwargs)


class TaskDetail(ScopedTaskView):
    def get(self, request, **kwargs):
        return Response(TaskDetailOutput(self.task, context=viewer_context(request, self.task)).data)

    @extend_schema(request=TaskPatch, responses=TaskDetailOutput)
    def patch(self, request, **kwargs):
        task = services.update_task(request.user, **kwargs, **validated(TaskPatch, request))
        return detail_response(request, task.workspace_id, task.pk)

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
        return detail_response(request, task.workspace_id, task.pk)


class Dependencies(ScopedTaskView):
    queryset = Task.objects.none()
    pagination_class = None

    @extend_schema(responses=DependencyOutput)
    def get(self, request, **kwargs):
        """Visible prerequisites and up to 200 visible direct dependents."""
        return Response(graph.summary(self.task, self.task.viewer, include_dependents=True))

    @extend_schema(request=DependencyInput, responses=DependencyOutput)
    def put(self, request, **kwargs):
        """Admins replace a TODO task's prerequisites. An empty array clears them."""
        require_admin(self.task.viewer)
        services.replace_dependencies(request.user, **kwargs, **validated(DependencyInput, request))
        self.task = selectors.task_detail(request.user, **kwargs)
        return self.get(request, **kwargs)


class DependencyGraph(GenericAPIView):
    serializer_class = GraphOutput
    pagination_class = None

    @extend_schema(parameters=[GraphParams], responses=GraphOutput)
    def get(self, request, workspace_id):
        """Visible graph capped at 200 nodes and 1000 edges. Depth applies around a root."""
        membership = current_membership(request.user, workspace_id)
        params = GraphParams(data=request.query_params)
        for key, values in request.query_params.lists():
            if key not in params.fields or len(values) != 1 or not values[0].isascii() or not values[0].isdigit():
                raise ValidationError({key: ["Expected a single positive integer parameter."]})
        params.is_valid(raise_exception=True)
        return Response(graph.graph(membership, **params.validated_data))


class Collaborators(ScopedTaskView):
    queryset = Task.objects.none()

    @extend_schema(responses=CollaboratorOutput(many=True))
    def get(self, request, **kwargs):
        """Current collaborators with public identities and addition times."""
        return Response(CollaboratorOutput(self.task.collaborators.all(), many=True).data)

    @extend_schema(request=CollaboratorInput, responses=CollaboratorOutput(many=True))
    def put(self, request, **kwargs):
        """Admins replace the set on TODO or IN_PROGRESS tasks. An empty array clears it."""
        rows = services.replace_collaborators(request.user, **kwargs, **validated(CollaboratorInput, request))
        return Response(CollaboratorOutput(rows, many=True).data)

    pagination_class = None


def workflow_response(request, result, status=200):
    task, attempt = result
    return detail_response(request, task.workspace_id, task.pk, status, attempt)


class Submit(WorkflowView):
    @extend_schema(request=SubmitInput, responses={201: WorkflowOutput})
    def post(self, request, **kwargs):
        result = services.submit_task(request.user, **kwargs, **validated(SubmitInput, request))
        return workflow_response(request, result, 201)


class Approve(WorkflowView):
    @extend_schema(request=ApproveInput, responses=WorkflowOutput)
    def post(self, request, **kwargs):
        result = services.review_task(request.user, **kwargs, decision=Decision.APPROVED,
                                      **validated(ApproveInput, request))
        return workflow_response(request, result)


class Reject(WorkflowView):
    @extend_schema(request=RejectInput, responses=WorkflowOutput)
    def post(self, request, **kwargs):
        result = services.review_task(request.user, **kwargs, decision=Decision.REJECTED,
                                      **validated(RejectInput, request))
        return workflow_response(request, result)


class SubmissionHistory(ListAPIView):
    serializer_class = SubmissionOutput
    queryset = Submission.objects.none()

    def get_queryset(self):
        task = selectors.task_detail(self.request.user, **self.kwargs)
        self.context = viewer_context(self.request, task)
        return selectors.attempts(task)

    def get_serializer_context(self):
        return getattr(self, "context", {})
