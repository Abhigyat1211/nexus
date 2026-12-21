# Phase 5 backend verification

## Try the 26 operations

Run PowerShell from the repository root with PostgreSQL and Memurai running. Keep the private .env from the [setup guide](../README.md). Upgrade the environment once to install the pinned local Swagger UI assets.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r backend/requirements.txt
& $python -m pip check
& $python backend/manage.py migrate --plan
& $python backend/manage.py migrate
& $python backend/manage.py runserver 127.0.0.1:8000
```

Open [Swagger on Django](http://127.0.0.1:8000/api/docs/) directly so the local static assets and API share one origin. The [live schema](http://127.0.0.1:8000/api/schema/) also supports the Accept header application/vnd.oai.openapi+json. The repository includes the [validated export](openapi.json). Both documentation routes are enabled for development and tests only.

1. Use the [seed command](workspaces.md) for local demo users or register accounts. Execute GET /api/v1/auth/csrf/ in Swagger before any auth POST. Swagger keeps the masked token in memory and supplies X-CSRFToken. Keep the page open through login so it receives the replacement token.
2. Execute login with username and password. In Authorize, paste the access value only into jwtAuth. The browser carries the HttpOnly refresh cookie. Do not paste secrets into documentation or issue reports. See the [cookie lifecycle](auth.md).
3. GET /api/v1/workspaces/ and use a returned ID in place of 3 below. Try the same workspace as an admin and a member. Use the [task walkthrough](tasks.md) for mutations. A refresh returns a new access value to use in Authorize.
4. Logout revokes the refresh cookie. Also clear the bearer value in Swagger, since issued access can remain usable for ten minutes.

Example GET requests using a workspace ID of 3:

```text
/api/v1/workspaces/3/tasks/?search=schema&priority=HIGH&ordering=deadline&page=1&page_size=20
/api/v1/workspaces/3/tasks/?status=SUBMITTED&ordering=-priority
/api/v1/workspaces/3/tasks/?deadline_from=2026-12-01&deadline_to=2026-12-31&overdue=true
/api/v1/workspaces/3/tasks/?assigned_to_me=true
/api/v1/workspaces/3/activity/?action=TASK_SUBMITTED&task_id=21
/api/v1/workspaces/3/dashboard/
```

## Read contract

The task selector checks current membership, scopes the workspace, excludes soft deletes and restricts members to current assignments before django-filter applies search. Title and description match case-insensitive substrings. status and priority use uppercase enums. Only admins can filter by assignee user ID. Both date bounds are inclusive ISO calendar dates. Boolean parameters accept true or false. assigned_to_me=false leaves existing permissions unchanged. overdue=false selects the complement of overdue.

Ordering accepts created_at, deadline or priority, optionally prefixed by a minus sign. ID breaks ties in the same direction. Default is newest first. Numeric ranking puts LOW before MEDIUM before HIGH. Unknown, repeated, blank and malformed filters return 400. A member's assignee filter returns 403. Positive page sizes default to 20 and are capped at 100. Invalid page numbers return 400 and valid page numbers beyond the results return 404. All lists return count, next, previous and results.

Activity starts with the authorized event queryset. Admins see workspace and soft-deleted task events. Members see only currently assigned live task events. An inaccessible task_id yields an empty result without a separate existence check. Public users exclude email. Events record task title, relevant changes, IDs and status transitions. The progress event records a change marker without the note content.

## Dashboard and cache

Each dashboard response includes scope, as_of_date, summary and assigned_to_me. For WORKSPACE the summary spans the active workspace, and the personal object is independent. For PERSONAL the same personal calculation supplies both objects. SQL uses filtered counts per scope. pending combines TODO, IN_PROGRESS and SUBMITTED. completed means APPROVED. awaiting_approval means SUBMITTED. overdue is a subset of pending whose deadline precedes the configured business date, initially Asia/Kolkata. A due date of today is on time. completion_rate is the percentage completed rounded to one decimal, or zero for an empty scope.

The dashboard alias uses these physical Redis keys with a 60-second TTL. Tests add a per-run prefix and use TEST_REDIS_URL.

```text
nexus:v1:dashboard:w:{workspace_id}:all:{YYYY-MM-DD}
nexus:v1:dashboard:w:{workspace_id}:u:{user_id}:{YYYY-MM-DD}
```

PostgreSQL verifies current membership and role before any metric lookup. Each entry contains only one numeric metric object. A miss loads SQL counts. After commit, the existing signal clears the workspace and affected personal keys, including both assignees on reassignment and users whose membership changes. If midnight passes, it clears both dates. A rollback discards the callback. There are no wildcard deletes.

A slow reader can calculate old counts before commit and write them after invalidation. A failed deletion can also leave old counts. TTL bounds the lifetime of an individual entry, so this is eventual consistency. Task and review decisions always read PostgreSQL. A dashboard cache failure is logged and the API can compute the result from SQL. A failed write to Redis cannot reverse a committed domain write.

## Rate limits and proxy boundary

The two cache aliases normally use the same Memurai service. A service-wide outage can therefore return 503 during throttling before the dashboard fallback runs. The default alias keeps quotas across workers. Excess requests return 429 with Retry-After when available.

| Variable | Default | Identity |
| --- | --- | --- |
| RATE_LOGIN | 10/min | IP |
| RATE_REGISTER | 5/min | IP |
| RATE_REFRESH | 30/min | IP |
| RATE_CSRF | 60/min | IP |
| RATE_LOGOUT | 30/min | IP |
| RATE_USER | 120/min | Authenticated user |
| RATE_WORKFLOW | 30/min | User, in addition to the general quota |

Restart Django after setting overrides. TRUSTED_PROXY_COUNT defaults to 0, which uses the connection peer and ignores forwarded addresses. Set a positive hop count only when untrusted clients cannot reach Django directly and the trusted proxies control forwarded headers. With local Vite, requests can share the loopback IP. DRF cache counters are approximate under concurrency. Use upstream DDoS controls and dedicated brute-force protections for production.

## Reproduce measurements

Use only the disposable nexus_test database. The profile is opt-in and creates temporary users and 1,000 tasks via the application services. The test transaction rolls back its fixture. PostgreSQL may still advance sequence values. PostgreSQL statistics and plans vary with data and machine state.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python backend/manage.py check
& $python backend/manage.py migrate --check
& $python backend/manage.py makemigrations --check --dry-run
& $python backend/manage.py test tests.test_reads --keepdb --noinput
& $python backend/manage.py test backend/tests --keepdb --noinput
& $python backend/manage.py test tests.profile_reads --keepdb --noinput
& $python backend/manage.py spectacular --validate --fail-on-warn --format openapi-json --file docs/openapi.json
```

Local full suite result was 41 tests passing in 38.261 seconds. The separate profile also passed. See [captured SQL counts and PostgreSQL plans](query-plans.txt). The page measurements include JWT lookup, permissions, pagination and serialization. They count SQL statements only.

| API | 1 row | 20 rows |
| --- | ---: | ---: |
| Workspaces | 4 | 4 |
| Directory | 4 | 4 |
| Tasks | 4 | 4 |
| Activity | 4 | 4 |

| Dashboard | Cold SQL | Warm SQL | Cold aggregate queries |
| --- | ---: | ---: | ---: |
| Admin | 4 | 2 | 2 |
| Member | 3 | 2 | 1 |

The two warm SQL calls resolve identity and membership. Redis bypasses only the counts.

## Seven required concepts and evidence

| Concept | Implementation and check |
| --- | --- |
| Indexing | PostgreSQL used task_ws_recent for the admin page. For the member it chose the assignee FK bitmap scan and a top-N sort. Measured execution was 0.155 ms and 0.251 ms respectively for these individual SQL statements, excluding planning and HTTP overhead. These are single observations, with no before/after speed claim. |
| ORM optimization | select_related joins creator, assignee, actor and membership user. A filtered Prefetch retrieves only the caller's role. Task detail uses the unique task/attempt pair. The paginated list omits submission history. |
| Atomic transactions | A failed review log rolls back both models. A rolled-back reassignment leaves all cached metrics unchanged. |
| Concurrency | Independent PostgreSQL connections prove blocking with pg_blocking_pids. Each review race yields one 200, one 409 and one final event. |
| Constraints | Direct invalid writes exercise unique membership, check constraints and partial submission uniqueness. The live database retained submission_one_pending and submission_one_approved after index cleanup. |
| RBAC | Tests cover cross-workspace access, demotion, removal, deleted activity, assignee-only views and authorization before cache reads. |
| Throttling | Tests cover IP and per-user limits, workflow and general quotas, 429, Retry-After and controlled 503 during Redis failure. |

The three index migrations remove five single-column indexes covered by full composite indexes on membership, activity and submission. Explicit reversible SQL avoids removing conditional uniqueness. The full task foreign-key indexes remain because partial indexes omit deleted rows. Indexes save scans for suitable query shapes but cost storage and write work. ORM joins reduce round trips but can return wider rows. Redis saves repeated aggregate work at the cost of invalidation and possible staleness. Ordinary B-tree indexes do not guarantee fast substring searches.
