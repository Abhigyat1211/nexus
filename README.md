# Nexus

A collaborative task management platform where teams plan work, track dependencies, collaborate in real time and review submissions before marking them complete.

**React 19 · Django REST Framework · PostgreSQL · Redis · Celery · Django Channels · Tailwind CSS**

[Live Application](https://nexus-seven-lac-23.vercel.app/) · [Explore Demo](https://nexus-seven-lac-23.vercel.app/demo) · [API Documentation](docs/openapi.json) · [Architecture](docs/architecture.md)

> The application runs on free hosting infrastructure. The backend may take approximately a minute to wake up after inactivity. The read-only demo requires no registration.

![Nexus workspace dashboard showing task metrics, workload and recent activity](docs/images/dashboard.png)

## What it does

- **Manage teams and workspaces** — Create independent workspaces, assign roles and control who can access or modify tasks.
- **Plan and track work** — Assign owners and collaborators, establish task dependencies, monitor deadlines and identify blocked work.
- **Review submissions** — Submit work for independent approval, request revisions and preserve the complete history of attempts and feedback.
- **Collaborate in real time** — Discuss tasks through comments, mention teammates, exchange channel messages and receive notifications.

## Engineering highlights

### Concurrent approval handling

Two administrators could review the same submission simultaneously. Nexus uses PostgreSQL row-level locking, atomic transactions and exact submission IDs to ensure only one decision succeeds. A competing review receives HTTP 409.

[Review implementation](backend/tasks/services.py) · [Concurrency tests](backend/tests/test_tasks.py)

### Reliable notification delivery

A notification could be lost if a database transaction succeeds but message delivery fails. Nexus stores notification events alongside business changes using the transactional outbox pattern. Workers process committed events with retry and recovery mechanisms.

[Outbox implementation](backend/events/outbox.py) · [Background tasks](backend/events/tasks.py)

### Real-time communication

WebSocket connections use short-lived, single-use authentication tickets. Redis distributes live events, while PostgreSQL stores message history so clients can recover missed messages after reconnecting.

[WebSocket consumer](backend/chat/consumer.py) · [Authentication and rate limits](backend/chat/limits.py)

### Private file handling

Attachments undergo file-type, size, structural and SHA-256 integrity checks. Downloads revalidate access permissions, and submitted file versions remain linked to their original attempts. Production configuration supports ClamAV scanning.

[Storage implementation](backend/attachments/storage.py) · [Attachment services](backend/attachments/services.py)

## Architecture

```mermaid
flowchart TD
    A[React + Vite] -->|REST API via Axios| B[Django REST Framework]
    A <-->|WebSockets| C[Django Channels]
    B --> D[(PostgreSQL)]
    B --> E[(Redis)]
    C --> D
    C <--> E
    F[Celery Beat] --> G[Redis Broker]
    G --> H[Celery Workers]
    H --> D
    H --> E
    B --> I[Private File Storage]
```

The diagram represents the full application architecture. The free hosted demo uses a lightweight background processing loop instead of dedicated Celery workers.

## Task lifecycle

```mermaid
flowchart LR
    A[To Do] -->|Prerequisites approved| B[In Progress]
    B -->|Submit work| C[Submitted]
    C -->|Approve| D[Approved]
    C -->|Reject with feedback| B
```

Each resubmission creates a separate attempt. Current and former contributors cannot review their own task. Task dependencies form a directed acyclic graph, with cycle detection preventing circular prerequisites.

## Quick start

### Prerequisites

- Python 3.14 and Node.js 24
- PostgreSQL 17
- Redis or Memurai on Windows
- Git

Start PostgreSQL and Redis locally. Create a PostgreSQL role named `nexus` and two databases owned by that role, `nexus_dev` and `nexus_test`.

### 1. Clone the repository

```bash
git clone https://github.com/Abhigyat1211/nexus.git
cd nexus
```

### 2. Install dependencies

**Windows — PowerShell**

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
npm.cmd ci --prefix frontend
Copy-Item .env.example .env
```

**macOS / Linux**

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
npm ci --prefix frontend
cp .env.example .env
```

### 3. Configure the environment

Set `PGPASSWORD` in `.env`. Generate independent values for `DJANGO_SECRET_KEY` and `JWT_SIGNING_KEY` by running the following command twice.

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Keep `.env` outside version control.

### 4. Start the backend

Set the development settings module in your terminal.

- Windows PowerShell — `$env:DJANGO_SETTINGS_MODULE="config.settings.dev"`
- macOS / Linux — `export DJANGO_SETTINGS_MODULE=config.settings.dev`

```bash
python backend/manage.py check_services
python backend/manage.py migrate
python -m uvicorn config.asgi:application --app-dir backend --port 8000 --ws websockets-sansio --ws-max-size 16384 --no-proxy-headers
```

### 5. Start the frontend

In a separate terminal at the repository root:

```bash
npm run dev --prefix frontend
```

Open `http://127.0.0.1:5173` locally. Swagger UI is available at `http://127.0.0.1:8000/api/docs/`.

For background notifications, reminders and file maintenance, follow the [Celery startup guide](docs/notifications.md).

## Testing

Run the following from a fresh terminal with the virtual environment activated and `DJANGO_SETTINGS_MODULE` unset. Reserve `nexus_test` exclusively for disposable test data.

```bash
python backend/manage.py test backend/tests tests.live_smoke tests.worker_smoke tests.load_smoke --keepdb --noinput
npm test --prefix frontend
npm run lint --prefix frontend
npm run build --prefix frontend
```

| Verification | Result |
|---|---|
| Backend tests | 98 passed |
| Frontend session tests | 3 passed |
| ESLint | Passed |
| Frontend production build | Passed |

Backend coverage includes authentication, permissions, database constraints, concurrent reviews, dependency cycles, transaction rollback, caching, notifications and WebSocket communication.

## Tradeoffs and limitations

- Workspace-level locking simplifies consistency but can serialize unrelated writes within busy workspaces.
- Dashboard caching reduces database queries but may briefly return stale metrics.
- Application-level rate limiting is approximate under concurrency.
- The free hosted deployment can experience cold starts and delayed background processing.
- File uploads are disabled on the hosted demo. Local structural validation does not detect all malicious content. Production scanning requires a separately configured ClamAV installation.
- The application has undergone local concurrency and integration testing. Large-scale production capacity has not been established.

## Documentation

| Document | Contents |
|---|---|
| [Architecture](docs/architecture.md) | Entity relationships, workflow and concurrency |
| [OpenAPI](docs/openapi.json) | REST API contract covering 55 operations |
| [Authentication](docs/auth.md) | JWT rotation, cookies and CSRF |
| [Task dependencies](docs/dependencies.md) | DAG validation and blocked tasks |
| [Collaboration](docs/collaboration.md) | Participants, comments and mentions |
| [Real-time communication](docs/realtime.md) | WebSocket protocol and reconnection |
| [Notifications](docs/notifications.md) | Transactional outbox and background workers |
| [Attachments](docs/attachments.md) | File validation, storage and recovery |
| [Frontend](docs/frontend.md) | React architecture and request lifecycle |
| [Verification](docs/verification-2.md) | Testing methodology and recorded results |
| [Deployment](docs/free-demo.md) | Free hosting architecture and limitations |
