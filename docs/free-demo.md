# Free portfolio deployment

Use an isolated Neon Free PostgreSQL database, one Render Free web service, one same-region Render Free Key Value instance and a Vercel Hobby project for personal use. Keep paid upgrades disabled. Check quotas before provisioning, especially shared Render compute hours. Never commit a provider environment export.

## Hosting configuration

1. Create a Neon database in Singapore. Use its database name, hostname, role and password only in Render environment variables. PostgreSQL verifies the server certificate and hostname.
2. The root render.yaml describes both Render resources for a new installation. Skip applying the Blueprint when the services already exist. Set the private Redis URL from the Key Value internal connection. External access stays disabled. The demo profile accepts only internal red- hostnames. Keep this Key Value instance dedicated to Nexus.
3. The API uses config.settings.render and one Uvicorn process. The startup command runs migrations before accepting traffic. Set SSL_CERT_FILE to /etc/ssl/certs/ca-certificates.crt and SSL_CERT_DIR to /etc/ssl/certs on the Linux runtime.
4. Deploy the frontend directory to Vercel with VITE_RENDER_HOST set to the exact Render hostname without a scheme or path. If using a different API, also replace the API destination in frontend/vercel.json. Set VERCEL_HOST on Render to the stable Vercel production hostname without a scheme or path. Use the stable domain for sign-in. Preview domains have no automatic trust.
5. Vercel rewrites /api requests to Render so the browser keeps same-origin refresh and CSRF cookies. The React client connects to Render over WSS with a short-lived ticket. After any domain change verify login, page reload, logout, a live channel and the notification inbox.

## Demo limits

The web process drains the PostgreSQL outbox and checks deadlines while awake. It stops when Render sleeps. Pending events survive in PostgreSQL, but scheduled reminders may be delayed or missed. This profile runs no separate Celery services. Development and regular production still use Celery.

The Redis instance is ephemeral. Use only synthetic portfolio data. Uploads are disabled because this tier has no persistent private disk or malware scanner. The local seed command is restricted to local storage. Do not copy local credentials, personal records or database dumps to the hosted application.

For durable deployments, follow [the production runbook](production.md).
