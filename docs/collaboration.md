# Nexus 2.0 backend phase 1

The API stays under /api/v1/. The original React client still uses the owner workflow. Use Swagger at /api/docs/ to exercise the new operations. The original design, query profile and verification documents describe the 1.0 baseline.

## Model and permission changes

Task.assigned_to remains the one primary owner. Only the owner starts, writes progress or submits. Admins manage participation on TODO and IN_PROGRESS tasks. An active collaborator can retrieve the task, see attempts and activity, comment and mention people who already have access. An Admin who was ever an owner or collaborator is ineligible to review that task, including after removal. Removing every independent Admin can prevent future submission. Submission and any change that would strand an existing pending attempt return 409.

TaskCollaborator records present access. TaskContributor preserves the first observed role. SubmissionParticipant freezes each attempt's roster including former contributors. Reassigning to an existing collaborator removes the redundant relationship. Workspace removal requires resolving active participation first.

## Requests

Use the current bearer token. Replace W with /api/v1/workspaces/{workspace_id}/ and T with W followed by tasks/{task_id}/. All participant IDs are user IDs.

| Request | Example or result |
| --- | --- |
| POST W tasks/ | {"title":"Review schema","assigned_to":3,"deadline":"2030-01-14","collaborator_ids":[4]} |
| GET T collaborators/ | Array of public user summaries nested under user, with added_at |
| PUT T collaborators/ | {"user_ids":[4,5]} replaces the whole set. An empty array clears it |
| POST T comments/ | {"body":"Please check the indexes","mentioned_user_ids":[4]} |
| GET T comments/?page_size=20 | Follow next or previous cursor links. Newest first, maximum 100 |
| PATCH T comments/{comment_id}/ | {"body":"Check the updated plan","mentioned_user_ids":[]} clears mentions. Omitting IDs preserves them |
| DELETE T comments/{comment_id}/ | 204. Author or Admin. The blank tombstone retains chronology |

Comments are plain text, 1–4000 trimmed characters, with at most ten distinct mention IDs. Only authors can edit. Render text without HTML interpretation. MAX_COLLABORATORS defaults to 20. RATE_COMMENT defaults to 30/min per user across mutations in addition to the general limit.

Task filters accept participation=owned, collaborating or all_mine. assigned_to_me=true remains owner only. Task detail exposes advisory allowed_actions. Each submission includes participant_snapshot and reviewer_eligible. The server repeats permission checks under the workspace lock.

Dashboard responses retain assigned_to_me and add collaborating_on and participating_in. A Member's summary covers the union. An Admin's summary covers the workspace. Personal Redis keys use v2 because the value now contains three metric sets. Workspace values retain v1. One extra batched collaborator query brings task pages to five SQL statements for both one and twenty tasks in the regression scenario.

## Migration and operations

Pause legacy writers and take a private PostgreSQL backup outside source control. Inspect migrate --plan and apply migrate. The data migration records owners from assignment events, known submitters and current owners. Unknown first dates use observation time. Only evidenced participants are attached to historical attempts. Pending work lacking an independent Admin stops the backfill. Correct the roster before retrying. No decisions are rewritten. This forward data migration has no destructive reverse. For disaster recovery restore the pre-upgrade dump into a separate database and verify before switching back. Preserve later writes before recovery.

OutboxEvent persists assignment, collaborator, submission, review, membership and mention facts in the business transaction. No worker or delivery is enabled yet. Candidate IDs require fresh authorization and actor suppression at delivery. No comments, credentials or file bodies belong in event payloads. Monitor pending rows until the worker phase.

## Verify from the repository root

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py backend/manage.py check
& $py backend/manage.py migrate --check
& $py backend/manage.py test tests.test_collaboration --keepdb --noinput
& $py backend/manage.py test backend/tests --keepdb --noinput
& $py backend/manage.py test tests.browser_smoke --keepdb --noinput
```

Reserve nexus_test and Redis database 1 for tests. The browser scenario covers the original UI. Test new features using the API suite.
