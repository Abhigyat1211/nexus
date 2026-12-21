# Accounts and browser sessions

Run both servers as described in the [README](../README.md). Keep the browser on http://127.0.0.1:5173 throughout. Vite preserves Host and forwards /api to Django. No cross-origin allowlist is needed. Restart Vite after changing proxy settings.

## Try the API with curl

From the repository root in PowerShell 7, use curl.exe 7.82 or newer via this [runnable sequence](auth-smoke.ps1).

```powershell
pwsh -NoProfile -File .\docs\auth-smoke.ps1
```

This registers one random local development user per run. Logout leaves the account in place. The script uses a temporary cookie jar, pipes credentials and headers through curl configuration on stdin, prints only operations and HTTP statuses, and removes the jar on exit. Avoid verbose request traces. Use the automated tests below for repeatable runs without adding development users.

| Step under /api/v1/auth/ | Request | Expected response |
| --- | --- | --- |
| GET csrf/ | No credentials | 200, masked csrf_token and csrftoken cookie |
| POST register/ | username, email, password, optional first_name and last_name | 201 private summary, no login |
| POST login/ | username and password | 200 access, user and fresh csrf_token. Replace the previous CSRF header value |
| GET me/ | Authorization header with Bearer followed by the access JWT | 200 private summary |
| POST refresh/ | Cookie jar and empty body | 200 new access and replacement refresh cookie |
| GET me/ | New bearer token | 200 same identity |
| POST logout/ | Cookie jar and empty body | 204, refresh cookie expired |

All four POSTs require the CSRF cookie and X-CSRFToken header. Django verifies their relationship and checks the browser origin. APIView bypasses the ordinary middleware view check, so the auth views explicitly call DRF's Django CSRF validator. JSON bodies accept only the listed keys. The private summary includes id, username, email, first_name and last_name. Public summaries omit email. This follows section 8.1 for registration where section 7.1 uses a different label.

## How the credentials work

1. Registration uses Django password validation, hashing and normalized email uniqueness. Login authenticates an active user and rotates the CSRF secret. Both unknown usernames and incorrect passwords yield the same 401.
2. A signed JWT contains readable claims. user_id identifies the account, token_type distinguishes access from refresh, iat and exp mark issue and expiry times, and jti identifies the individual token. The server verifies the signature using a dedicated key. Keep the 10-minute access token in client memory. The JWT establishes identity. Future workspace permissions will come from current database membership.
3. The browser carries refresh_token only under /api/v1/auth/ on the issuing host. HttpOnly prevents direct JavaScript reads. SameSite=Lax and explicit CSRF checks protect cookie requests. Production requires Secure over HTTPS. Local HTTP development disables Secure. Token responses use no-store.
4. Refresh verifies the signed token and active user. The request that creates the unique blacklist entry issues the replacement in the same database transaction. Each rotation starts another seven days. There is no absolute session cap. Missing, expired, malformed or reused refresh credentials return 401. Tabs racing to refresh can conflict. Future clients should share one in-flight renewal per tab and retry an eligible 401 once.
5. Logout blacklists a valid refresh and clears the same cookie path. Missing or expired cookies also yield 204 with valid CSRF. Previously issued access remains usable until expiry for an active account. A network failure or 503 does not confirm logout.

## Verification and operations

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python backend/manage.py check
& $python backend/manage.py migrate --check
& $python backend/manage.py showmigrations token_blacklist
& $python backend/manage.py test backend/tests --keepdb
& $python backend/manage.py spectacular --validate
```

The suite uses nexus_test, a separate Redis logical database, a per-run cache prefix and enforced CSRF checks. Keep Memurai running. The installed blacklist migrations already supply the outstanding and revoked token tables. Periodically run Django's flushexpiredtokens command to remove expired records.

Redis throttles use per-minute IP limits of 5 registrations, 10 logins, 30 refreshes, 30 logouts and 60 CSRF requests. Protected calls share 120 requests per user per minute. Excess requests receive 429. A Redis connection failure yields 503. DRF counters are approximate. Forwarded client IPs are ignored until a trusted proxy chain is configured. A reverse proxy can therefore group clients under one quota. Configure and verify that boundary before deployment.
