# Nexus 2.0 verification · phases 8 and 9

## Phase 10 release check

96 tests passed in 82.519 seconds after adding the optional Release Lab seed and regenerating the 55-operation OpenAPI contract for Nexus 2.0.0. The seed test runs the upgrade twice, checks task and chat counts and verifies two blocked tasks. Strict schema validation and the frozen contract comparison passed. The 40-read smoke run measured a median of 34.9 ms and p95 of 209.9 ms.

## Phase 8 and 9 results

- 95 backend tests passed in 69.769 seconds, including live, worker, configuration and load checks.
- 40 authenticated reads passed. Median 32.9 ms and p95 189.8 ms in this run.
- Chrome passed the original workflow in 50.410 seconds and the extension workflow in 35.635 seconds.
- All three frontend session tests, ESLint and the Vite production build passed.
- Dependency consistency, Django checks, service connectivity, migration checks and strict OpenAPI validation passed.

## Scope

Local native PostgreSQL and Memurai, isolated nexus_test fixtures, temporary private files and Chrome. The application uses the existing migrations. No live production data, hosted infrastructure or cloud credentials were used.

| Requirement | Evidence |
| --- | --- |
| Authentication, CSRF, rotation and current membership | test_auth, test_workspaces, test_acceptance, frontend session tests |
| Review serialization, rollback and conflicting DAG updates | test_tasks, test_dependencies, test_collaboration |
| User visibility, dashboards, query budgets and throttles | test_reads, test_acceptance, test_workspaces |
| Private file visibility, scanner outcomes and immutable history | test_attachments with simulated scanner exit codes and timeout |
| Reminder deduplication, lost job recovery, inbox | test_notifications and worker_smoke with a real local Celery worker and broker |
| Chat access, missed revocation, simultaneous sends, connection recovery | test_chat, live_smoke and the extension browser suite |
| Production configuration | test_production spawns fresh interpreters with generated keys and dummy service names |
| API compatibility | test_frozen_contract compares the live schema to docs/openapi.json |
| Concurrent requests | load_smoke uses four threads and independent Django API clients, one workspace and one task |

## Reproduce from the repository root

Run sequentially in a fresh PowerShell terminal with development dependencies installed. Keep DJANGO_SETTINGS_MODULE unset and leave production secrets out of this environment.

~~~powershell
$python = '.venv/Scripts/python.exe'
& $python -m pip check
& $python backend/manage.py check
& $python backend/manage.py check_services
& $python backend/manage.py makemigrations --check --dry-run
& $python backend/manage.py migrate --check
& $python backend/manage.py test backend/tests tests.live_smoke tests.worker_smoke tests.load_smoke --keepdb --noinput
& $python backend/manage.py spectacular --validate --fail-on-warn --file .venv/phase9.yaml
npm.cmd run lint --prefix frontend
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
& $python backend/manage.py test tests.browser_smoke --keepdb --noinput
$env:NEXUS_V2 = '1'
& $python backend/manage.py test tests.browser_smoke --keepdb --noinput
Remove-Item Env:NEXUS_V2
~~~

## Boundaries

The local read burst excludes network, proxy and browser time. It does not establish production capacity. The deployment check leaves security.W005 and security.W021 visible for the domain owner. No real ClamAV daemon, hosted TLS connections, backup restore or production monitoring were exercised. See the [production runbook](production.md) before deployment.
