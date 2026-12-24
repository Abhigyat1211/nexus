from .models import ActivityLog


def record_event(workspace, actor, action, *, task=None, **details):
    # Let failures propagate so the caller's transaction rolls back the mutation.
    if task is not None:
        if task.workspace_id != workspace.pk:
            raise ValueError("Task belongs to a different workspace.")
        details["task_title"] = task.title
    return ActivityLog.objects.create(workspace=workspace, actor=actor, action=action, task=task, details=details)
