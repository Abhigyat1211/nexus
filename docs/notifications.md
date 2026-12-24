# Notifications and background work · Phase 4

PostgreSQL owns the outbox, inbox, read timestamps and preferences. Memurai carries Celery jobs.
Django serves the inbox even if the worker is offline. The existing throttle cache still needs to be available.
Live connections signal changes. The REST inbox recovers missed updates.

## Windows startup

Run these commands from the repository root after starting native PostgreSQL and Memurai.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py runserver
```

Open **three additional PowerShell terminals** at the repository root. Run one command in each.
Use only one Beat scheduler. Stop each process with Ctrl+C.

```powershell
.\.venv\Scripts\python.exe -m celery --workdir=backend -A config.celery:app worker --pool=solo -Q nexus.events -n events@%h -l INFO
.\.venv\Scripts\python.exe -m celery --workdir=backend -A config.celery:app worker --pool=solo -Q nexus.storage -n storage@%h -l INFO
.\.venv\Scripts\python.exe -m celery --workdir=backend -A config.celery:app beat -l INFO
```

The Windows solo pool runs one task at a time. Keep file maintenance on its own worker. Use a tested Linux
worker configuration for production. Do not rely on solo to terminate a hung job. Worker processes must use
the same Django settings and database as the API. For production explicitly supply DJANGO_SETTINGS_MODULE
and CELERY_BROKER_URL through the environment. Never expose the Redis port publicly.

Development reads CELERY_BROKER_URL from the root .env, falling back to the REDIS_URL server with database 2
for the native setup. Example value `redis://localhost:6379/2`. Development cache uses DB 0.
The Django test runner forces isolated DB 1 for cache and DB 3 with a random key prefix for jobs.
Logical DBs share memory and availability. A non-evicting, persistent broker is preferable in production.

| Scheduled work | Interval | Result |
|---|---|---|
| Dispatch | 10 seconds | Claim up to 50 due or expired events, publish IDs and tokens |
| Reminder scan | 15 minutes | Record eligible tomorrow, today and overdue events in Asia/Kolkata |
| File maintenance | 1 hour | Run reconcile_files --apply with the private local adapter enabled |

Starting Beat and both workers processes prior pending events and runs file cleanup under the
[attachment retention policy](attachments.md). Inspect `reconcile_files` first for a dry run. The local
development policy performs structural checks only. Production requires the [scanner and private mount](production.md#file-release-gate).

## Delivery guarantees

1. A successful domain transaction records the business change and an event with candidate identities.
2. The dispatcher locks a due event using SKIP LOCKED, assigns a fresh 120-second lease and commits
   before contacting Memurai. A failed publish pauses that batch and schedules a retry.
3. A consumer locks the workspace then the event. Old tokens and completed jobs have no effect.
   It rechecks membership, current visibility, exact attempt, role and optional preferences.
   Self-generated alerts are suppressed. Reminder events have no actor.
4. The consumer commits the eligible notification rows and DONE together. A unique constraint
   protects each event, recipient and notification type. Zero recipients is a valid success.
   An after-commit Django signal carries IDs for later live hints.
5. A lost job becomes eligible again when the lease expires. Processing or publishing failures back
   off exponentially. After eight failed attempts an event becomes DEAD for operator review.

Delivery is at least once with idempotent database effects. An outage can delay alerts.
Reminder identity includes task, recipient, exact deadline and period. Overdue tasks generate one
catch-up per distinct deadline. An approval or changed deadline suppresses stale pending reminders.
No reminder changes a task's state. Historical decisions link to the original submission ID.

## Inbox API

All routes below require a bearer access token and follow `/api/v1/notifications/`.

| Method and path | Usage |
|---|---|
| GET base path | Optional workspace_id, unread=true/false, type, page_size (1–100, default 20), cursor |
| GET unread-count/ | Optional workspace_id. Returns unread_count |
| POST {notification_id}/read/ | Empty body. Returns the notification and preserves the first read timestamp |
| POST read-all/ | `{"through_id":421,"workspace_id":3}`. Workspace optional. Returns updated and remaining scoped unread_count |
| GET preferences/ | Missing categories default to enabled |
| PUT preferences/ | `{"MENTIONS":true,"DEADLINE_REMINDERS":true,"OVERDUE_REMINDERS":false}` |

Use the signed next_cursor unchanged with the same filters. The response contains results and has_more.
Targets carry server-issued IDs. The feed uses current task titles and excludes lost access and deleted
targets. Read-all uses an inclusive ID cutoff, so newer IDs remain unread. Preferences affect future
delivery only. Core workflow alerts cannot be disabled.

## Verification and recovery

Run one test command at a time because they share the local nexus_test database.

```powershell
.\.venv\Scripts\python.exe backend\manage.py test backend/tests --keepdb --noinput
.\.venv\Scripts\python.exe backend\manage.py test tests.worker_smoke --keepdb --noinput
.\.venv\Scripts\python.exe backend\manage.py outbox_status
```

The worker smoke test starts a real solo consumer in a test thread. It drops a job from an isolated queue,
forces lease expiry and checks that redispatch completes without duplicates. It never restarts Memurai.
For a DEAD event, investigate the safe error code and fix its cause before running
`python backend/manage.py outbox_status --retry EVENT_UUID` from the activated project environment.
Monitor the oldest pending entry, dead rows and worker availability. Never flush Redis as a retry strategy.
