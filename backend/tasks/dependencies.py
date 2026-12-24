"""Graph mutations run under the same workspace lock as task transitions."""
from collections import defaultdict, deque

from django.conf import settings
from django.db.models import Exists, OuterRef
from rest_framework.exceptions import NotFound, ValidationError

from activity.models import Action
from activity.services import record_event
from common.errors import Conflict
from dashboard.invalidation import invalidate_after_commit
from events.services import emit
from .models import Status, TaskCollaborator, TaskDependency


def unmet(task_id=OuterRef("pk")):
    return TaskDependency.objects.filter(task_id=task_id).exclude(
        depends_on__status=Status.APPROVED, depends_on__deleted_at=None)


def require_ready(task):
    if unmet(task.pk).exists():
        raise Conflict("Finish all prerequisites first.", "blocked_task")


def has_dependents(task):
    return task.downstream.filter(task__deleted_at=None).exists()


def validate_graph(active, target, proposed):
    # Kahn's algorithm removes ready nodes. A cycle leaves nodes with positive indegree.
    degree = dict.fromkeys(active.values_list("pk", flat=True), 0)
    if not proposed.issubset(degree):
        raise NotFound()
    children = defaultdict(list)
    edges = TaskDependency.objects.filter(task__in=active, depends_on__in=active).exclude(task_id=target)
    for parent, child in edges.values_list("depends_on_id", "task_id"):
        children[parent].append(child)
        degree[child] += 1
    for parent in proposed:
        children[parent].append(target)
        degree[target] += 1
    ready = deque(pk for pk, count in degree.items() if count == 0)
    while ready:
        for child in children[ready.popleft()]:
            degree[child] -= 1
            if degree[child] == 0:
                ready.append(child)
    if any(degree.values()):
        raise Conflict("That prerequisite would create a cycle.", "dependency_cycle")


def notify_ready(workspace, actor, tasks):
    # One approval may release many tasks. Load their participant IDs together.
    people = {t.pk: {t.assigned_to_id} for t in tasks}
    if not people:
        return
    for pk, uid in TaskCollaborator.objects.filter(task_id__in=people.keys()).values_list("task_id", "user_id"):
        people[pk].add(uid)
    for task in tasks:
        change = record_event(workspace, actor, Action.TASK_UNBLOCKED, task=task)
        emit("TASK_UNBLOCKED", workspace, actor, "TASK", task.pk, people[task.pk], mutation=change.pk)
    invalidate_after_commit(workspace.pk, *set().union(*people.values()))


def release_dependents(workspace, actor, approved):
    # Only direct children lost an unmet requirement. They remain TODO.
    ready = workspace.tasks.filter(deleted_at=None, status=Status.TODO,
                                   requirements__depends_on=approved).filter(~Exists(unmet()))
    notify_ready(workspace, actor, list(ready.order_by("pk").select_for_update(of=("self",))))


def set_prerequisites(workspace, actor, task, prerequisite_ids):
    if task.status != Status.TODO:
        raise Conflict("Only TODO tasks can change prerequisites.", "dependency_target_not_todo")
    if (len(prerequisite_ids) > settings.MAX_PREREQUISITES
            or any(type(pk) is not int or not 0 < pk < 2**63 for pk in prerequisite_ids)
            or len(set(prerequisite_ids)) != len(prerequisite_ids)):
        raise ValidationError({"prerequisite_ids": ["Use distinct positive task IDs within the limit."]})
    proposed = set(prerequisite_ids)
    previous = set(task.requirements.values_list("depends_on_id", flat=True))
    if previous == proposed:
        return
    validate_graph(workspace.tasks.filter(deleted_at=None), task.pk, proposed)
    blocked = unmet(task.pk).exists()
    task.requirements.filter(depends_on_id__in=previous - proposed).delete()
    TaskDependency.objects.bulk_create([
        TaskDependency(task=task, depends_on_id=pk, created_by=actor) for pk in proposed - previous
    ])
    # Activity is also visible to participants who may lack access to the other tasks.
    record_event(workspace, actor, Action.DEPENDENCIES_UPDATED, task=task,
                 added_count=len(proposed - previous), removed_count=len(previous - proposed))
    if blocked and not unmet(task.pk).exists():
        notify_ready(workspace, actor, [task])
    else:
        invalidate_after_commit(workspace.pk, task.assigned_to_id, *task.collaborators.values_list("user_id", flat=True))
