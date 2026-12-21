# Phase 6 backend verification

**47 tests passed in 41.146 seconds** on Python 3.14.6 with PostgreSQL and Memurai. [Full test output](verification-output.txt) includes individual names. The 404 for demo_eve is an expected denial. No test failed in this run. Browser integration, deployment and production load remain unverified.

## Run it safely

Use PowerShell in the repository root. Follow the [local setup](../README.md) for a fresh installation. The existing virtual environment matched all 22 pins. Keep PostgreSQL and Memurai running. The test runner uses local nexus_test and Redis DB 1. Reserve them for tests. The concurrency suite flushes database rows even with --keepdb, which preserves the database itself.

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m pip check
& $py backend/manage.py check
& $py backend/manage.py migrate --check
& $py backend/manage.py makemigrations --check --dry-run
& $py backend/manage.py test backend/tests --settings=config.settings.test --keepdb --noinput -v 2
& $py backend/manage.py test tests.test_acceptance --keepdb --noinput
& $py backend/manage.py test tests.test_tasks.ReviewRaceTests --keepdb --noinput -v 2
& $py backend/manage.py test tests.test_reads --keepdb --noinput
& $py backend/manage.py spectacular --validate --fail-on-warn --format openapi-json --file "$env:TEMP\nexus-candidate.json"
```

The local checks returned “No broken requirements found”, “System check identified no issues”, “No planned migration operations” and “No changes detected”. A fresh schema matched the [frozen export](openapi.json) in commit 7489afc. The schema test also compares the live test endpoint with the saved JSON. Investigate differences before changing the contract.

**Safety fix.** Previously the test configuration compared connection strings, so equivalent Redis URLs could point at the same logical store. An inherited settings module could also override the test defaults. Tests now reject non-test settings, enforce local database names and ports, reject Redis DB overrides, use per-run cache namespaces and generate separate signing keys. A deliberate invocation with development settings raised ImproperlyConfigured before test execution. No public API changed.

## What an assertion proves

Start with known data, perform an action and compare the observed result with the expected result. For example, after a stale approval the response must be 409. Reading the database must also show the new attempt is still pending. A status check alone could miss an unintended write.

- **Smoke** checks basic availability. Start Django and request /api/v1/health/. Both dependency flags should be true. This cannot prove authorization or workflow correctness.
- **API integration** sends a request through Django routing, authentication, serializers and services, then checks HTTP responses and stored rows. The auth suite enables CSRF checks explicitly. Most tests use TestCase so fixture changes roll back automatically.
- **Transaction and concurrency** test two different guarantees. Force a log insertion failure and verify no partial review or callback survives. For a race, TransactionTestCase allows real commits. Two independent API clients run on separate PostgreSQL sessions. The test pauses the first before commit and verifies pg_blocking_pids from another connection. After release, exactly one response is 200 and one is 409, with a coherent task, attempt and single review event. Timeouts and finally blocks bound waits and close connections.
- **Constraint tests** deliberately bypass serializers. An isolated atomic block must raise IntegrityError on an invalid insert or update. The savepoint rolls back just that operation, so the next assertion can still query the database.

## Requirement to test map

All modules below are in [backend/tests](../backend/tests). The optional large profile is separate from the 47-test suite.

| Requirement | Evidence |
| --- | --- |
| CSRF, generic login failures, expired credentials, rotation, blacklist, cookies, logout, normalized email and forbidden staff input | test_auth.AuthTests and test_foundation.UserDatabaseTests |
| Creator membership, duplicate membership, scoped IDs, staff restrictions, last admin, atomic creation | test_workspaces.WorkspaceTests and MembershipRaceTests |
| Multiple roles, outsider, non-assignee, current assignment, action actors, timestamps and attempt IDs | test_acceptance.DemoAndContractTests and AcceptanceTests |
| CRUD, assignment, soft deletion, attempt history, rejection, stale decisions, self-review, no reviewer, no stranded tasks | test_tasks.TaskTests |
| Invalid DB states and failed audit insertion | TaskTests.test_database_guards, TaskTests.test_failed_review_log_rolls_back and WorkspaceTests.test_atomic_rollback |
| Simultaneous approve/approve, approve/reject and reject/reject | test_tasks.ReviewRaceTests |
| Search, page boundaries, role-scoped counts, real Redis TTL, cache failures, reassignment, rollback, midnight | test_reads.ReadTests and AcceptanceTests.test_kolkata_midnight_changes_filter_and_dashboard |
| Fixed query counts, filtered prefetch, indexes | ReadTests.test_no_per_row_queries, WorkspaceTests.test_filtered_prefetch_constant_queries and the [Phase 5 profile](query-plans.txt) |
| IP, user and workflow throttles, 429, Retry-After, controlled 503 | AuthTests.test_throttle_and_cache_failure, ReadTests.test_throttle_boundaries_and_shared_store and TaskTests.test_workflow_quota_shared_across_actions |
| OpenAPI and local-only demo | DemoAndContractTests.test_frozen_contract, test_local_guard and test_mentor_seed_repeatable_and_scoped |

## Mentor checklist

The optional seed adds four new local users and two workspaces. It prompts for a shared demo-only password and never resets existing accounts. A rerun preserves the previous demonstration state. The command was tested twice inside a rolled-back test fixture. It has not populated your development database.

```powershell
& $py backend/manage.py seed_demo
& $py backend/manage.py runserver 127.0.0.1:8000
# From another terminal
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/
```

1. Open [Swagger](http://127.0.0.1:8000/api/docs/). Use separate browser profiles for independent sessions. GET /api/v1/auth/csrf/, POST /api/v1/auth/login/ and authorize jwtAuth with the access token. See the [cookie-aware example](auth.md).
2. GET /api/v1/workspaces/ as mentor_alice. Show ADMIN in Mentor Engineering and MEMBER in Mentor Research. mentor_bob is the other Engineering admin, mentor_cara is its member and mentor_dana is outside Engineering. Dana's Engineering detail request must return 404.
3. Use the actual Engineering ID in W = /api/v1/workspaces/{id}/. GET W dashboard/ as Alice. On seed day expect four tasks, three pending, one approved, one overdue, one awaiting approval and 25% completion. Cara sees only her two assignments.
4. GET W tasks/?search=schema&priority=HIGH&page_size=1. As Cara, POST tasks/{task_id}/start/ with an empty body and submit/ with `{"notes":"First draft"}`. As Bob, POST reject/ with the actual submission_id and nonblank feedback. Resubmit as Cara.
5. As Alice, try approve/ with the old ID for 409. Approve the new ID for 200. GET submissions/ and W activity/?task_id={task_id}. Confirm the two decisions, authors and timestamps. See [full request examples](tasks.md).
6. Run the separate review race command above. Use the [query and cache measurements](backend-reads.md) to explain why warm reads still check identity and membership.

## API inventory

The export contains 19 paths and 26 method/path pairs. All paths below are relative to /api/v1/ and use trailing slashes. W is workspaces/{workspace_id}/ and T is W followed by tasks/{task_id}/.

| Group | Methods |
| --- | --- |
| Auth (6) | GET auth/csrf/ and auth/me/. POST auth/register/, auth/login/, auth/refresh/ and auth/logout/ |
| Workspaces (8) | GET and POST workspaces/. GET and PATCH W. GET and POST W members/. PATCH and DELETE W members/{membership_id}/ |
| Tasks (10) | GET and POST W tasks/. GET, PATCH and DELETE T. POST T start/, submit/, approve/ and reject/. GET T submissions/ |
| Reads (2) | GET W dashboard/ and W activity/ |

The request flow remains DRF view → explicit serializer → scoped read selector or transactional service → PostgreSQL. Redis supplies quotas and cached counts. The workspace lock precedes task and submission locks. No frontend implementation is included in this phase.
