from django.db import migrations
from django.utils import timezone


def backfill(apps, schema_editor):
    Task = apps.get_model("tasks", "Task")
    Contributor = apps.get_model("tasks", "TaskContributor")
    Participant = apps.get_model("tasks", "SubmissionParticipant")
    Activity = apps.get_model("activity", "ActivityLog")
    Member = apps.get_model("workspaces", "WorkspaceMembership")
    observed = timezone.now()
    for task in Task.objects.iterator(chunk_size=200):
        # Assignment events and submitters prove participation. Unknown dates stay at observation time.
        known = {task.assigned_to_id: observed}
        for event in Activity.objects.filter(task=task, workspace_id=task.workspace_id, action="TASK_ASSIGNED"):
            for key in ("from_user_id", "to_user_id"):
                uid = event.details.get(key)
                if uid:
                    known[uid] = min(event.created_at, known.get(uid, observed))
        attempts = list(task.submissions.order_by("attempt_number"))
        for attempt in attempts:
            uid = attempt.submitted_by_id
            known[uid] = min(attempt.submitted_at, known.get(uid, observed))
        Contributor.objects.bulk_create([
            Contributor(task_id=task.pk, user_id=uid, first_role="OWNER", first_participated_at=when)
            for uid, when in known.items()
        ])
        for attempt in attempts:
            ids = {u for u, when in known.items() if when <= attempt.submitted_at}
            ids.add(attempt.submitted_by_id)
            Participant.objects.bulk_create([
                Participant(submission_id=attempt.pk, user_id=u,
                            participant_type="OWNER" if u == attempt.submitted_by_id else "FORMER_CONTRIBUTOR")
                for u in ids
            ])
            if attempt.decision == "PENDING" and not Member.objects.filter(
                workspace_id=task.workspace_id, role="ADMIN", user__is_active=True
            ).exclude(user_id__in=known).exists():
                raise RuntimeError(f"Task {task.pk} needs an independent admin before migration.")


class Migration(migrations.Migration):
    dependencies = [
        ("tasks", "0003_submissionparticipant_taskcollaborator_and_more"),
        ("activity", "0004_remove_activitylog_activity_action_valid_and_more"),
        ("workspaces", "0002_trim_redundant_indexes"),
    ]
    operations = [migrations.RunPython(backfill)]
