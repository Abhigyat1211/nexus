"""Visibility controls the diagram, never the workflow or cycle validation."""
from django.db.models import Count, Exists, F, Q
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from workspaces.models import Role
from .dependencies import unmet
from .models import TaskDependency
from .selectors import visible_tasks

NODE_LIMIT = 200
EDGE_LIMIT = 1000


def summary(task, membership, include_dependents=False):
    visible = visible_tasks(membership).order_by("pk")
    fields = ("id", "title", "status", "priority")
    parents = list(visible.filter(downstream__task=task).values(*fields))
    visible_unmet = sum(row["status"] != "APPROVED" for row in parents)
    result = {"prerequisites": parents, "is_blocked": task.is_blocked,
              "hidden_unmet_count": max(0, task.unmet_prerequisite_count - visible_unmet)}
    if include_dependents:
        children = list(visible.filter(requirements__depends_on=task).values(*fields)[:NODE_LIMIT + 1])
        result.update(dependents=children[:NODE_LIMIT], truncated=len(children) > NODE_LIMIT)
    return result


def neighborhood(visible, root, depth, limit):
    # Expand one layer per query. Hidden nodes cannot act as bridges.
    ordered = [get_object_or_404(visible.only("pk"), pk=root).pk]
    seen = set(ordered)
    frontier = ordered
    for _ in range(depth):
        parents = TaskDependency.objects.filter(task_id__in=frontier).values("depends_on_id")
        children = TaskDependency.objects.filter(depends_on_id__in=frontier).values("task_id")
        adjacent = visible.exclude(pk__in=seen).filter(Q(pk__in=parents) | Q(pk__in=children))
        frontier = list(adjacent.values_list("pk", flat=True)[:limit + 1 - len(seen)])
        ordered.extend(frontier)
        seen.update(frontier)
        if not frontier or len(seen) > limit:
            break
    return ordered


def graph(membership, root_task_id=None, depth=2, limit=NODE_LIMIT):
    visible = visible_tasks(membership).order_by("pk")
    ids = (neighborhood(visible, root_task_id, depth, limit) if root_task_id else
           list(visible.values_list("pk", flat=True)[:limit + 1]))
    # A visible parent omitted by the size cap is not a private prerequisite.
    hidden = unmet().exclude(depends_on_id__in=visible.values("pk"))
    counts = hidden.values("task_id").annotate(n=Count("pk")).values("n")
    rows = visible.filter(pk__in=ids[:limit]).annotate(is_blocked=Exists(unmet()),
                                                        hidden_unmet_count=Coalesce(counts, 0))
    nodes = list(rows.values("id", "title", "priority", "status", "is_blocked", "hidden_unmet_count"))
    selected = [node["id"] for node in nodes]
    links = TaskDependency.objects.filter(task_id__in=selected, depends_on_id__in=selected)
    edges = list(links.order_by("task_id", "depends_on_id").values(
        "task_id", prerequisite_id=F("depends_on_id"))[:EDGE_LIMIT + 1])
    return {"scope": "WORKSPACE" if membership.role == Role.ADMIN else "PERSONAL_PARTICIPATION",
            "nodes": nodes, "edges": edges[:EDGE_LIMIT],
            "truncated": len(ids) > limit or len(edges) > EDGE_LIMIT}
