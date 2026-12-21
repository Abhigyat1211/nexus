# Nexus

Nexus is a collaborative task manager for teams that review work before marking it complete. Each resubmission creates a new attempt so reviewers can see what changed and why earlier work was returned.

![Nexus dashboard showing demo workspace metrics, assignments and activity](docs/images/dashboard.png)

[Setup](#windows-setup) · [Demo](#demo-workflow) · [API](#api-reference) · [Tests](#verification)

## How it works

- **Workspace permissions** — Admins assign tasks and manage access. Members see their own tasks and related activity. The same person can have different roles across workspaces.
- **Review history** — Rejection requires feedback. Each new attempt receives a distinct ID. Nobody can review their own submission.
- **Concurrency** — Django locks the workspace, task and attempt in order. The service checks the current role and attempt before committing the decision and activity together. A competing review receives HTTP 409.
- **Search and reporting** — Filter by text, deadline, priority, assignee or status. Dashboard counts use scoped SQL aggregates and a 60-second cache with targeted invalidation after commit.
- **Sessions** — Short-lived JWT access tokens stay in memory. Rotating refresh tokens use an HttpOnly cookie, explicit CSRF checks and a blacklist.

```mermaid
flowchart LR
    A[React 19 · Router · Tailwind] -->|Axios /api/v1/| B[Django 5.2 · REST Framework]
    B -->|Durable records| C[(PostgreSQL)]
    B -->|Dashboard metrics and quotas| D[(Redis via Memurai)]
```

## Repository layout

| Directory | Responsibility |
| --- | --- |
| `backend/accounts`, `backend/workspaces` | User identity, JWT lifecycle, membership and permissions |
| `backend/tasks`, `backend/activity` | Workflow services, attempts, filtering and audit events |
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
| BUSINESS_TIME_ZONE | Asia/Kolkata calendar dates with timezone-aware timestamps |
| DJANGO_SETTINGS_MODULE | manage.py defaults to config.settings.dev and selects config.settings.test for test. WSGI and ASGI default to config.settings.prod |
| DJANGO_ALLOWED_HOSTS | Production only, comma-separated explicit hostnames without spaces |

Production reads process variables directly. Supply fresh production credentials and keys, enforce HTTPS and configure the same public origin for API and UI. Debug is disabled and secure session, CSRF and refresh cookie flags are enabled. Local development permits HTTP on loopback. The Vite proxy preserves the original host for CSRF checks.

## Check and migrate

Run from the root once credentials are set. Inspect existing tables and the plan before the first migration. Stop if the database contains an unrelated schema or previous auth migrations using a different user model.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python backend/manage.py check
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
.\.venv\Scripts\python.exe backend/manage.py runserver 127.0.0.1:8000
```

Start Vite in a second terminal at the same root.

```powershell
npm.cmd run dev --prefix frontend
```

Open http://127.0.0.1:5173/ and verify the development proxy in another terminal.

```powershell
Invoke-RestMethod http://127.0.0.1:5173/api/v1/health/
```

Vite forwards /api to Django on port 8000. The development-only health route runs SELECT 1 and a short-lived Redis cache write/read. Both must pass for HTTP 200. A 503 identifies the failing dependency. Django runserver can fail its migration check before serving requests if PostgreSQL credentials are missing. Use Ctrl+C to stop each server.

## Demo workflow

After migrating the development database, optionally create demo accounts and workspaces. The command prompts for a demo-only password and preserves previous demo progress.

```powershell
.\.venv\Scripts\python.exe backend/manage.py seed_demo
```

1. Sign in as `mentor_alice` and open **Mentor Engineering**. Create a task assigned to `mentor_cara`.
2. In a separate browser profile, sign in as `mentor_cara`. Open **My Tasks**, start the task, save progress and submit.
3. As Alice, open **Approvals** and reject with feedback. As Cara, refresh, revise and resubmit.
4. Approve the new attempt as Alice. Compare the two decisions in **Submission History** and inspect **Activity**.

For your own workspace, register each account first. Admins add existing users by exact username.

## API reference

All 26 product operations use `/api/v1/` and trailing slashes. Open [local Swagger UI](http://127.0.0.1:8000/api/docs/) or inspect the [OpenAPI contract](docs/openapi.json).

| Group | Operations | Example |
| --- | ---: | --- |
| Authentication | 6 | `GET auth/me/` |
| Workspaces and membership | 8 | `POST workspaces/{id}/members/` |
| Tasks and submissions | 10 | `POST workspaces/{id}/tasks/{task_id}/approve/` |
| Dashboard and activity | 2 | `GET workspaces/{id}/dashboard/` |

See the [authentication walkthrough](docs/auth.md), [workspace permissions](docs/workspaces.md) and [task examples](docs/tasks.md) for request bodies and role rules.

## Verification

**Use disposable test storage.** The runner uses local `nexus_test` and Redis DB 1. Tests can clear test rows even with `--keepdb`, which preserves the database itself.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python backend/manage.py test backend/tests --keepdb --noinput
& $python backend/manage.py spectacular --validate --fail-on-warn --file "$env:TEMP/nexus-schema.yaml"
npm.cmd run lint --prefix frontend
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
```

Optional browser scenario with Chrome installed and port 5187 free. It starts Django and Vite with temporary accounts.

```powershell
& $python backend/manage.py test tests.browser_smoke --keepdb --noinput
```

## Design and tradeoffs

- [Technical design](docs/technical-design.md) and [frontend architecture](docs/frontend.md)
- [Caching, query measurements and rate limits](docs/backend-reads.md)
- [Backend verification report](docs/backend-verification.md) and [recorded output](docs/verification-output.txt)

Workspace locking can queue unrelated writes within a busy team. Dashboard updates are request driven and may briefly show stale metrics. Dashboard cache failures can fall back to PostgreSQL, while a throttle store outage can return 503. Concurrent browser tabs can compete for refresh rotation. Issued access tokens can remain valid until expiry after logout.
