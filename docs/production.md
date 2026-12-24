# Nexus 2.0 production runbook

Use one public HTTPS hostname, a private ASGI listener, PostgreSQL, Redis and separate Linux worker processes. No cloud account, DNS record or live resource is provisioned by this guide.

## Process settings

Set these through the runtime secret manager on **every** Django, Celery and migration process. Production ignores the development .env. Never put these values in VITE_ variables, source control, command arguments or browser logs.

| Variable | Policy |
| --- | --- |
| DJANGO_SETTINGS_MODULE | config.settings.prod |
| DJANGO_SECRET_KEY and JWT_SIGNING_KEY | Generate independently with secrets.token_urlsafe(64). Store in the secret manager. Rotation can invalidate sessions. |
| DJANGO_ALLOWED_HOSTS | Explicit public DNS hostnames, comma separated |
| WS_ORIGINS | Exact HTTPS origins on those hosts, no trailing slash. Use the standard HTTPS port. |
| TRUSTED_PROXY_COUNT | 0 when Uvicorn resolves the client IP from a trusted proxy |
| PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD | Dedicated production PostgreSQL database, least privilege credentials, TLS certificate matching the DNS hostname |
| PGSSLROOTCERT | Path to provider CA bundle if the default libpq trust file is unavailable |
| REDIS_URL, CELERY_BROKER_URL, WS_REDIS_URL | Three separate TLS Redis endpoints or logical DBs. Use rediss://user:encoded-password@host:port/db with no query string. Install trusted CA certificates. Use a persistent non-evicting broker. |
| PRIVATE_FILE_ROOT, CLAMDSCAN | Omit both to disable files. See below before enabling. |

Never export production settings into a development or test terminal. Use the pinned backend requirements and npm ci with the frontend lockfile. Build with npm run build under frontend. Publish only frontend/dist to the web root.

## Edge and process layout

Serve the SPA and APIs from the same origin. Preserve Host, overwrite forwarded protocol and client address at the edge, reject unexpected hosts, and prevent direct access to Uvicorn. Enable HTTPS redirects, support WebSocket upgrades on /ws/, forward /api/ without path rewriting and limit uploads at the edge to 11 MiB including multipart overhead. Apply SPA index fallback only outside these paths. Never cache authenticated API responses. Do not add a wildcard CORS policy. Serve hashed frontend assets with long cache lifetimes and revalidate index.html.

Example commands run from backend with the production environment loaded. This example assumes a reverse proxy on the same machine. Adapt the bind and trusted proxy addresses to the host. Run the first checks and migration once per release after a verified snapshot. Run the last four commands as separate supervised processes, with just one Beat scheduler.

~~~sh
python manage.py check --deploy
python manage.py check_services
python manage.py migrate --plan
python manage.py migrate --noinput
python manage.py migrate --check
python -m uvicorn config.asgi:application --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1 --ws websockets-sansio --ws-max-size 16384 --lifespan off --no-access-log
python -m celery -A config.celery:app worker -Q nexus.events -n events@%h -l INFO
python -m celery -A config.celery:app worker -Q nexus.storage -n storage@%h -l INFO
python -m celery -A config.celery:app beat -l INFO --schedule /var/lib/nexus/celerybeat-schedule
~~~

Pre-create the Beat state directory with restricted write access. The one-hour HSTS policy applies to the application host. Django warnings security.W005 and security.W021 remain until the domain owner approves HTTPS for every subdomain and separately decides on preload. Review all other warnings. See the [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/) and [Uvicorn settings](https://www.uvicorn.org/settings/).

## File release gate

Use an absolute private persistent directory shared by the API and storage worker, outside all document roots. Restrict access to the application account and remove execute permissions on uploaded files. An ephemeral filesystem is unsuitable. Set CLAMDSCAN to the absolute executable path and configure a local private clamd socket, current signatures, stream limits above 10 MiB and archive inspection with alerts on scan limits. Verify the scanner on each runtime image. See [clamdscan options](https://manpages.debian.org/testing/clamdscan/clamdscan.1.en.html).

The scanner receives verified bytes on stdin outside transaction locks. A clean exit permits final ownership and task checks. Detection, timeout or scanner error prevents release. Investigate failed rows and scanner health before attempting a new upload with a fresh ID. The scan is synchronous with a 15-second timeout. Bound request concurrency and monitor latency. A provider without shared storage needs a private object-storage adapter before enabling files. Test clean upload, scanner outage, restricted download and a backup restore before launch.

## Operations and recovery

- Schedule check_services privately. It checks PostgreSQL and Redis connectivity only. Verify worker heartbeats, Beat dispatch, real socket subscription and authenticated API requests separately.
- Collect process logs centrally. Exclude query strings, credentials, cookies, tokens, file bytes and request bodies. Alert on 5xx spikes, sustained 429s, high latency, disk pressure, lost worker heartbeats and dead events. Inspect python manage.py outbox_status and the oldest pending or expired lease. Investigate causes before retrying a dead event.
- Enable encrypted PostgreSQL backups and point-in-time recovery with the provider. Back up the private volume separately with consistent timestamps. Before a release, take a recovery point, verify retention and restore both into an isolated environment with outbound workers stopped. Compare task and submission counts and validate referenced file digests. Run reconcile_files without --apply on that copy. Record restore duration and data loss window.
- Keep the previous build available. If verification fails, pause writers and workers, restore a compatible application version and check schema compatibility before rolling back. Use a verified restore into a new database for incompatible changes. Reconcile the outbox before resuming Beat.
- Verify live login, refresh cookie flags, CSRF rejection, role isolation, concurrent reviews, chat reconnection, reminder delivery and disabled public API docs. Run a representative staging load test and set capacity limits before public traffic.
