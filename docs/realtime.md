# Workspace chat and live transport · backend phase 5

**Every current workspace member can read channel history**, including messages written before joining.
Do not paste confidential task details into the message body. A structured task link is checked separately
for each viewer. The server sends no title or task ID when the link is unavailable to that viewer.

## Windows development

Use native PostgreSQL and Memurai. In the repository root, load the existing .env and use the ASGI server
on port 8000 for both HTTP and WebSockets. Stop any runserver instance on that port first.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe backend\manage.py migrate
$env:DJANGO_SETTINGS_MODULE = "config.settings.dev"
.\.venv\Scripts\python.exe -m uvicorn config.asgi:application --app-dir backend --host 127.0.0.1 --port 8000 --ws websockets-sansio --ws-max-size 16384 --ws-max-queue 32 --no-proxy-headers
```

Use a fresh terminal for tests. The server command explicitly selects development settings. The ASGI
module defaults to production when no settings module is set. Regular Django runserver still serves REST.
Run the [Celery workers and Beat](notifications.md) for notification materialization. Chat delivery
itself only requires Django ASGI, PostgreSQL and Memurai.

| Option | Local behavior |
|---|---|
| WS_REDIS_URL | Defaults to the native REDIS_URL host on logical DB 4. Test settings force DB 5 and a random namespace |
| WS_ORIGINS | Comma-separated exact browser origins. Development defaults to localhost and 127.0.0.1 on 5173 and 8000 |
| ASGI URL | ws://127.0.0.1:8000/ws/v1/realtime/ for a local client |

React opens one authenticated socket through Vite's /ws proxy. HTTP requests use /api. Use the direct
ASGI URL only for clients connecting outside Vite. Production requires WSS, explicit HTTPS origins, private Redis
and a reverse proxy that supports upgrade, bounded frames, handshake limits and a trusted client IP policy.
The default production origin list is empty. Do not copy local development origins into production.

## HTTP API

Obtain a bearer access token through the [existing login flow](auth.md). Use [Swagger](http://127.0.0.1:8000/api/docs/).
All channel paths below follow `/api/v1/workspaces/{workspace_id}/channels/`.

| Method and path | Behavior |
|---|---|
| GET base path | Active channels by ID, normal page/page_size, optional include_archived=true. Returns last_sequence, last_read_sequence, unread_count |
| POST base path | Admin only. Name and optional description. Up to 30 active channels including general |
| PATCH {channel_id}/ | Admin changes name or description. Lowercase slug names stay unique even after archive |
| POST {channel_id}/archive/ | Admin only, empty body. Archive is permanent and read-only. General cannot be archived or renamed |
| GET {channel_id}/messages/ | Latest first, or older with before_sequence. Use after_sequence for ascending catch-up. Limit 1–100, default 50 |
| POST {channel_id}/messages/ | Same payload and limits as chat.send without frame or routing fields. Returns 201 new, 200 identical retry, 409 conflicting retry |
| PUT {channel_id}/read-state/ | Send last_read_sequence as an integer. Cursor cannot decrease or pass the current high-water mark |
| POST /api/v1/realtime/ticket/ | Global endpoint, bearer, empty body. Returns 201 with ticket and expires_at. Never persist or log the ticket |

A channel starts at sequence zero. Committed messages receive consecutive numbers under the workspace
and channel locks. The message, mentions, sequence increment and mention outbox event commit together.
New members start at the current high-water mark. Removal clears their read cursors. Archived channels
return zero unread. Sending does not mark unseen messages read.

## WebSocket protocol

Open one socket without query parameters. Authenticate within five seconds using a fresh one-use ticket
in the first JSON frame. Replace the examples' IDs with current workspace and channel IDs.

```json
{"type":"auth","ticket":"<fresh opaque ticket>"}
{"type":"chat.subscribe","request_id":"open-1","workspace_id":3,"channel_id":8}
{"type":"chat.send","request_id":"send-1","workspace_id":3,"channel_id":8,"client_message_id":"28893149-9101-4f6a-84b8-66e63035c875","body":"Please review the change","mentioned_user_ids":[12],"task_ref_id":42}
{"type":"ping","request_id":"check-1"}
{"type":"chat.unsubscribe","request_id":"leave-1","channel_id":8}
```

Each line is one frame. Use a nonempty request_id string up to 100 characters. Generate one client_message_id
UUID per intended message. The mention list and task reference are optional. Omit task_ref_id for plain chat.
Messages accept up to 4,000 characters and 10 distinct active member IDs. Render plain text without HTML.

| Response or event | Client behavior |
|---|---|
| auth.ok | user_id and expires_at. Refresh HTTP access and obtain a fresh ticket before reconnecting |
| chat.subscribed | New workspace_id, channel_id and high_water_sequence. Replaces the previous subscription |
| chat.ack | request_id and committed message. Only the sender receives client_message_id |
| chat.message | workspace_id, channel_id, sequence and viewer-specific message. Deduplicate against acknowledgements |
| notification.created | notification_id and workspace_id only. Refetch the authorized REST inbox |
| workspace.access_changed | Refresh membership and discard stale workspace state. Revocation closes an affected subscription |
| chat.unsubscribed / pong | Match request_id |
| error / auth.error | Inspect code and optional retry_after. Correct the request or reauthenticate |

### Reconnection

Subscribe first, buffer live messages, and recover history using the subscription high-water sequence.
After a disconnect, request after_sequence using the last **contiguous** confirmed sequence. Continue with
next_after_sequence while has_more is true. Merge buffered rows by channel and sequence. For older pages
use next_before_sequence. A gap, focus change or periodic refresh should trigger another reconciliation.
Retry a lost acknowledgement with the same client UUID and content. For new connections use exponential
backoff with jitter up to 30 seconds, and stop on logout or loss of access.

### Boundaries

Redis stores a hash-derived key for each 30-second ticket. Lua consumes it atomically. Authentication never
outlives the originating JWT or ten minutes. The server checks active users and current membership on protected
delivery and periodically revalidates idle sessions. A browser should close its socket on logout. Existing
access tokens can remain valid until expiry. Pending frames authorized before revocation may still arrive.

- Text JSON only, maximum 16 KiB per frame. Close codes include 1008 for invalid transport, 1009 for size,
  1011 for temporary failure, 4401 for authentication, 4403 for revocation and 4429 for connection limits.
- Shared rolling budgets allow 30 sends per user per minute, 5 per user/channel per 5 seconds across both
  transports, 15 tickets per user per minute and 60 tickets per IP per minute.
- Up to three authenticated sockets per user, ten unauthenticated slots per IP and 60 connection attempts per IP
  per minute. Redis leases expire after disconnects or crashes. Security-critical quota failures refuse work.
- Redis fan-out is transient. The live layer sends identifiers after commit. Each receiver resolves authorized
  data again. PostgreSQL history and the REST inbox recover missing hints.

## Tests

Run these sequentially from the root in a fresh PowerShell terminal. The live tests launch and stop temporary
loopback Uvicorn processes with isolated test settings. No external service is needed beyond PostgreSQL and Memurai.

```powershell
.\.venv\Scripts\python.exe backend\manage.py test tests.test_chat --keepdb --noinput
.\.venv\Scripts\python.exe backend\manage.py test tests.live_smoke --keepdb --noinput
.\.venv\Scripts\python.exe backend\manage.py test backend/tests --keepdb --noinput
```
