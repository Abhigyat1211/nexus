# Nexus 2.0

Nexus helps teams track work from assignment to independent approval. A team can see which tasks are blocked, discuss changes in context and compare each submission with the feedback it received.

**React 19 | Django REST Framework | PostgreSQL | Redis | Celery | Django Channels**

[Live read-only API sample](https://nexus-api-bxd4.onrender.com/api/v1/demo/) · [Free hosting setup and limits](docs/free-demo.md)

[Windows setup](#windows-setup) | [Start locally](#start-locally) | [Demo](#demo-workflow) | [API](#api-reference) | [Architecture](docs/architecture.md) | [Verification](docs/verification-2.md) | [Production](docs/production.md)

![Workspace dashboard with workload, blocked tasks and activity](docs/images/dashboard.png)

## What teams can do

- **Plan a release.** [Dependency checks](docs/dependencies.md) prevent cycles and block work until prerequisites are approved.
- **Work together.** [Owners and collaborators](docs/collaboration.md) can discuss tasks, mention teammates and attach [private files](docs/attachments.md) to submissions.
- **Follow changes.** [Workspace chat](docs/realtime.md) supports live messages and reconnect recovery. An [inbox and scheduled reminders](docs/notifications.md) keep updates available after sign-out.

[Dependency graph screenshot](docs/images/dependencies.png) | [Chat screenshot](docs/images/chat.png) | [Frontend guide](docs/frontend.md)

## How it works

- **Workspace permissions** — Admins assign tasks and manage access. Members can access tasks they own or collaborate on and related activity. The same person can have different roles across workspaces.
- **Review history** — Rejection requires feedback. Each new attempt receives a distinct ID. Current and former contributors cannot review that task.
- **Concurrency** — Django locks the workspace, task and attempt in order. The service checks the current role and attempt before committing the decision and activity together. A competing review receives HTTP 409.
- **Search and reporting** — Filter by text, deadline, priority, assignee or status. Dashboard counts use scoped SQL aggregates and a 60-second cache with targeted invalidation after commit.
- **Sessions** — Short-lived JWT access tokens stay in memory. Rotating refresh tokens use an HttpOnly cookie, explicit CSRF checks and a blacklist.

```mermaid
flowchart LR
    UI[React SPA] -->|Axios /api/v1/| API[Django REST Framework]
    UI <-->|WebSocket| WS[Django Channels]
    API --> DB[(PostgreSQL)]
    WS --> DB
    WS <--> Live[(Redis channel layer)]
    API --> Cache[(Redis cache and quotas)]
    API --> Files[Private files]
    Beat[Celery Beat] --> Broker[(Redis broker)]
    Broker --> Worker[Celery workers]
    Worker --> DB
    Worker --> Files
    Worker --> Live
```

See the [entity relationships and review sequence](docs/architecture.md) for the transaction boundaries.

## Repository layout

| Directory | Responsibility |
| --- | --- |
| `backend/accounts`, `backend/workspaces` | User identity, JWT lifecycle, membership and permissions |
| `backend/tasks`, `backend/activity` | Workflow services, attempts, filtering and audit events |
| `backend/attachments` | Private storage, integrity checks, submission links and cleanup |
| `backend/chat` | Workspace channels, message history, read cursors and WebSocket access |
| `backend/comments`, `backend/events` | Task discussion, scoped mentions, transactional outbox, reminders and inbox |
| `backend/dashboard` | Aggregation and cache invalidation |
| `backend/common`, `backend/config` | Pagination, throttles, settings, routing and API schema |
| `frontend/src` | React routes, pages, components, contexts, hooks, API client and styling |
| `backend/tests`, `frontend/tests` | Database, API, browser and session tests |
| `docs` | Technical design, OpenAPI export and verification records |

## Windows setup

Use PowerShell. Skip cloning and changing directory if already in the repository. No Docker is required. Verified with Python 3.14.6 x64, Node 24.19.0, npm 11.17.0 and native PostgreSQL 17 and Memurai services. On a fresh checkout use the following commands. Skip virtual environment creation if it already exists.

```powershell
git clone https://github.com/Abhigyat1211/nexus.git
Set-Location nexus
py -3.14 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r backend/requirements.txt
& $python -m pip check
npm.cmd ci --prefix frontend
if (!(Test-Path .env)) { Copy-Item .env.example .env }
Get-Service *postgres*,*memurai*
```

The explicit Python path avoids PowerShell activation policy changes. On a new machine install native PostgreSQL and Memurai, start both Windows services and use pgAdmin to create a login role nexus and two UTF-8 databases owned by it, nexus_dev and nexus_test. Skip creation for existing databases. Reserve nexus_test for disposable test data. Verify the role can create tables in both databases. The test runner may need CREATEDB if the test database does not exist.

### Private configuration

Edit the root .env locally. Keep it outside Git and frontend code. Process variables take precedence. Set PGPASSWORD privately. Quote passwords containing spaces or # with single quotes. For a new checkout, generate missing keys with this command after copying the example.

```powershell
@'
from pathlib import Path
from secrets import token_urlsafe
path = Path(".env")
lines = path.read_text(encoding="utf-8").splitlines()
for i, line in enumerate(lines):
    if line in ("DJANGO_SECRET_KEY=", "JWT_SIGNING_KEY="):
        lines[i] += token_urlsafe(64)
path.write_text("\n".join(lines) + "\n", encoding="utf-8")
'@ | & $python -
```

| Setting | Purpose |
| --- | --- |
| PGHOST, PGPORT, PGUSER, PGPASSWORD | Native PostgreSQL on localhost:5432 as nexus |
| PGDATABASE, PGTESTDATABASE | Development database and explicit Django test database |
| REDIS_URL, TEST_REDIS_URL | Memurai on localhost:6379, logical databases 0 and 1 with separate key prefixes. Reserve DB 1 for tests |
| DJANGO_SECRET_KEY, JWT_SIGNING_KEY | Independent secrets for Django signing and bearer tokens |
| CELERY_BROKER_URL, WS_REDIS_URL | Local Redis databases 2 and 4. Reserve 3 and 5 for isolated tests |
| WS_ORIGINS | Exact allowed browser origins for WebSockets |
| BUSINESS_TIME_ZONE | Asia/Kolkata calendar dates with timezone-aware timestamps |
| DJANGO_SETTINGS_MODULE | manage.py defaults to config.settings.dev and selects config.settings.test for test. WSGI and ASGI default to config.settings.prod |
| DJANGO_ALLOWED_HOSTS | Production only, comma-separated explicit hostnames without spaces |

Production reads process variables directly. Supply fresh production credentials and keys, enforce HTTPS and configure the same public origin for API and UI. Debug is disabled and secure session, CSRF and refresh cookie flags are enabled. Local development permits HTTP on loopback. The Vite proxy preserves the original host for CSRF checks.

## Check and migrate

Run from the root once credentials are set. Inspect existing tables and the plan before the first migration. Stop if the database contains an unrelated schema or previous auth migrations using a different user model.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python backend/manage.py check
& $python backend/manage.py check_services
& $python backend/manage.py shell -c "from django.db import connection; print(connection.introspection.table_names())"
& $python backend/manage.py makemigrations --check --dry-run
& $python backend/manage.py migrate --plan
```

For the intended database with a compatible plan, apply the checked-in migrations and verify them.

```powershell
& $python backend/manage.py migrate
& $python backend/manage.py showmigrations
& $python backend/manage.py migrate --check
```

## Start locally

Start Django after migration in one PowerShell terminal at the repository root.

```powershell
$env:DJANGO_SETTINGS_MODULE = "config.settings.dev"
.\.venv\Scripts\python.exe -m uvicorn config.asgi:application --app-dir backend --host 127.0.0.1 --port 8000 --ws websockets-sansio --ws-max-size 16384 --ws-max-queue 32 --no-proxy-headers
```

Start Vite in a second terminal at the same root.

```powershell
npm.cmd run dev --prefix frontend
```

Open http://127.0.0.1:5173/ and verify the development proxy in another terminal.

```powershell
Invoke-RestMethod http://127.0.0.1:5173/api/v1/health/
```

Use the [worker and scheduler commands](docs/notifications.md#windows-startup) for inbox delivery, reminders and file maintenance. Uvicorn serves both REST and WebSockets. Start tests in a fresh terminal so development settings do not override test isolation.

Vite proxies /api and /ws to Django on port 8000. The development-only health route runs SELECT 1 and a short-lived Redis cache write/read. Both must pass for HTTP 200. A 503 identifies the failing dependency. Django runserver can fail its migration check before serving requests if PostgreSQL credentials are missing. Use Ctrl+C to stop each server.

## Demo workflow

Explore the [read-only tour](http://127.0.0.1:5173/demo) without an account. For the interactive demo, run this command against the local development database. A fresh seed prompts for a demo-only password. Existing demo accounts keep their passwords and progress.

```powershell
.\.venv\Scripts\python.exe backend/manage.py seed_demo --release
```

| Account | Engineering | Release Lab | Research |
| --- | --- | --- | --- |
| mentor_alice | Admin | Admin | Member |
| mentor_bob | Admin | Admin | Outside |
| mentor_cara | Member | Member | Outside |
| mentor_dana | Outside | Outside | Admin |

1. Open **Release Lab** as Alice and Cara in separate browser profiles. In **Dependencies**, find the chain from **Review release API** to **Run integration checks** to **Publish release notes**. Alice sees the entire chain. Cara sees only tasks she participates in.
2. As Alice, reject the API submission with feedback. As Cara, revise and resubmit. Approve the new attempt as Alice. Inspect both attempts and the newly unblocked checks.
3. As Cara, start the checks. Mention Bob in a comment, attach a small trusted text file and submit. Bob collaborated on this task, so Alice must review it.
4. Open **Chat** and follow the task link in **#general**. With workers running, check the inbox for mentions. Sign in as Dana to demonstrate workspace isolation.

Omit `--release` for the original two-workspace demo. To add your own teammates, register them first and enter their exact usernames.

## API reference

All 55 product operations use `/api/v1/` and trailing slashes. Open [local Swagger UI](http://127.0.0.1:8000/api/docs/) or inspect the [OpenAPI contract](docs/openapi.json).

| Group | Operations | Example |
| --- | ---: | --- |
| Public read-only tour | 1 | `GET demo/` |
| Authentication | 6 | `GET auth/me/` |
| Workspaces and membership | 8 | `POST workspaces/{id}/members/` |
| Tasks and submissions | 10 | `POST workspaces/{id}/tasks/{task_id}/approve/` |
| Collaborators and comments | 6 | `GET workspaces/{id}/tasks/{task_id}/comments/` |
| Chat and live transport | 8 | `GET workspaces/{id}/channels/` |
| Notifications | 6 | `GET notifications/unread-count/` |
| Attachments | 5 | `GET workspaces/{id}/tasks/{task_id}/attachments/` |
| Dependencies | 3 | `GET workspaces/{id}/dependency-graph/` |
| Dashboard and activity | 2 | `GET workspaces/{id}/dashboard/` |

The WebSocket endpoint `/ws/v1/realtime/` uses a one-time ticket. See the [transport contract](docs/realtime.md). Regenerate the REST schema from the repository root with `.\.venv\Scripts\python.exe backend/manage.py spectacular --format openapi-json --validate --fail-on-warn --file docs/openapi.json`.

See the [authentication walkthrough](docs/auth.md), [workspace permissions](docs/workspaces.md) and [task examples](docs/tasks.md) for request bodies and role rules.

## Verification

**Use disposable test storage.** The runner uses local `nexus_test` and Redis DB 1. Tests can clear test rows even with `--keepdb`, which preserves the database itself.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python backend/manage.py test backend/tests tests.live_smoke tests.worker_smoke tests.load_smoke --keepdb --noinput
& $python backend/manage.py spectacular --validate --fail-on-warn --file "$env:TEMP/nexus-schema.yaml"
npm.cmd run lint --prefix frontend
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
```

Optional browser scenario with Chrome installed and port 5187 free. It starts Django and Vite with temporary accounts.

```powershell
& $python backend/manage.py test tests.browser_smoke --keepdb --noinput
$env:NEXUS_V2 = "1"
& $python backend/manage.py test tests.browser_smoke --keepdb --noinput
Remove-Item Env:NEXUS_V2
```

## Design and tradeoffs

- [Original 1.0 design](docs/technical-design.md) and [frontend architecture](docs/frontend.md)
- [Caching, query measurements and rate limits](docs/backend-reads.md)
- [Historical 1.0 verification report](docs/backend-verification.md) and [recorded output](docs/verification-output.txt)

Workspace locking can queue unrelated writes within a busy team. Dashboard updates are request driven and may briefly show stale metrics. Dashboard cache failures can fall back to PostgreSQL, while a throttle store outage can return 503. Concurrent browser tabs can compete for refresh rotation. Issued access tokens can remain valid until expiry after logout.
