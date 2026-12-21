# Task lifecycle and PostgreSQL verification

Use [local setup](../README.md), [authentication](auth.md) and the [workspace seed](workspaces.md). Use one bearer token per actor. In the seed, demo_alice and demo_bob are Admins and demo_cara is a Member. Use the directory entry's user.id for assigned_to. The membership ID is only for managing membership.

W means /api/v1/workspaces/{workspace_id}/ and T means W followed by tasks/{task_id}/. Send JSON with trailing slashes. Lists use page and page_size, default 20 and maximum 100. Tasks sort newest first with descending ID as a tiebreaker. See [filter and ordering rules](backend-reads.md).

| Method and path | Who | Payload and response |
| --- | --- | --- |
| GET W tasks/ | Members own assignments, Admins all | 200 page of active task rows |
| POST W tasks/ | Admin | title, assigned_to, deadline, optional description and priority. 201 detail |
| GET T | Visible task | 200 detail with progress_notes and current_submission |
| PATCH T | Admin or assignee | 200 detail. Admin metadata only in TODO or IN_PROGRESS. Assignee progress_notes only IN_PROGRESS |
| DELETE T | Admin | 204 soft deletion except SUBMITTED |
| POST T start/ | Assignee | Empty body, TODO becomes IN_PROGRESS. 200 detail |
| POST T submit/ | Assignee | Nonblank notes. 201 task and submission |
| POST T approve/ | Other Admin | submission_id and optional feedback. 200 task and submission |
| POST T reject/ | Other Admin | submission_id and required nonblank feedback. 200 task and submission |
| GET T submissions/ | Visible task | 200 page of attempts, latest first |
| GET W activity/ | Workspace member | 200 page of visible events, newest first. Optional task_id and action |

Only Admins see workspace-level events and deleted task events. Members see events for currently assigned live tasks. Reassignment retains status and submission history, clears progress notes and removes the previous member's access. Combining assigned_to and progress_notes is invalid. Neither status nor submission_version is client-writable.

## Replay the walkthrough

These are actual IDs from an isolated APIClient run that was rolled back. Substitute your own IDs from API responses. Fetch the current task detail before deciding an attempt.

| Actor | Request | JSON | Observed |
| --- | --- | --- | --- |
| Alice | POST W tasks/ | `{"title":"Schema","assigned_to":7,"deadline":"2026-12-23"}` with Cara's user ID substituted for 7 | 201, task 30 |
| Cara | GET W tasks/ | | 200 |
| Cara | POST T start/ | `{}` | 200 IN_PROGRESS |
| Cara | PATCH T | `{"progress_notes":"Testing"}` | 200 |
| Cara | POST T submit/ | `{"notes":"Draft"}` | 201 attempt 1, ID 31 |
| Bob | POST T reject/ | `{"submission_id":31,"feedback":"Revise"}` | 200 IN_PROGRESS |
| Cara | POST T submit/ | `{"notes":"Fixed"}` | 201 attempt 2, ID 32 |
| Alice | POST T approve/ | `{"submission_id":31}` | 409 stale attempt |
| Alice | POST T approve/ | `{"submission_id":32}` | 200 APPROVED |
| Cara | GET T and GET T submissions/ | | 200 latest 32, two retained attempts |
| Alice | DELETE T, then GET T | | 204 then 404 |
| Bob and Cara | GET W activity/?task_id=30 | | 200, nine events for Bob and zero for Cara |

The database showed task 30 with submission_version 2 and approved_at set. Submission 31 retained Bob's rejection. Submission 32 held Alice's approval. Soft deletion retained both. The demonstration rolled back to zero task and submission rows.

## Integrity and concurrency

A task stores current state. An attempt stores its own immutable author, notes and number. Only one transition from PENDING to a final decision is allowed through the services. There are no direct attempt edit or delete operations. The database enforces unique attempt numbers and at most one pending and one approved attempt per task. Cross-row rules and the append-only application history depend on controlled service writes.

Every task write runs in an atomic transaction. Lock the workspace and re-read membership, then lock the scoped non-deleted task and finally the exact requested attempt for review. A foreign attempt returns 404. A valid attempt that is no longer current and pending returns 409. The number and ID distinguish a resubmission from the earlier pending state. Failed event insertion rolls back both decision and task. PostgreSQL locks serialize all writes within one workspace, limiting same-workspace throughput.

The concurrency tests use two HTTP requests through independent DRF test clients and database connections. They pause the first after event insertion and verify pg_blocking_pids on a third connection before allowing commit. Each approve/approve, approve/reject and reject/reject pair must yield one 200, one 409 and exactly one final event.

Workflow requests share a 30/min per-user quota alongside the general 120/min quota. The dashboard invalidation hook schedules a signal after commit with the workspace, affected user IDs and business date. The dashboard receiver deletes the affected Redis keys after commit.

## Reproduce from the repository root

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python backend/manage.py sqlmigrate tasks 0001
& $python backend/manage.py sqlmigrate activity 0002
& $python backend/manage.py migrate --plan
& $python backend/manage.py migrate
& $python backend/manage.py migrate --check
& $python backend/manage.py makemigrations --check --dry-run
& $python backend/manage.py test tests.test_tasks.ReviewRaceTests --keepdb -v 2
& $python backend/manage.py test backend/tests --keepdb --noinput
& $python backend/manage.py spectacular --validate --fail-on-warn
```

The test suite uses the disposable nexus_test database and isolated Redis keys. TransactionTestCase flushes test rows between concurrency tests. Keep personal or development records out of that database.
