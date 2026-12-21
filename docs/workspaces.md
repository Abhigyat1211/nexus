# Workspace membership and audit events

The API uses the access JWT from [authentication](auth.md). Send Authorization with Bearer followed by the access token, and Content-Type application/json for writes. The role is always read from PostgreSQL. Staff, superuser and creator status grant no additional rights.

W represents /api/v1/workspaces/{workspace_id}/. Use a membership ID from the directory when updating or removing a member. User IDs and membership IDs are independent.

| Method and path | Caller | Input | Success |
| --- | --- | --- | --- |
| GET /api/v1/workspaces/ | Authenticated | page, page_size | 200 own workspaces |
| POST /api/v1/workspaces/ | Authenticated | name, optional description | 201 workspace with my_role ADMIN |
| GET W | Member or Admin | | 200 workspace |
| PATCH W | Admin | name and/or description | 200 workspace |
| GET W members/ | Member or Admin | page, page_size | 200 directory |
| POST W members/ | Admin | exact active username, optional role default MEMBER | 201 membership |
| PATCH W members/{membership_id}/ | Admin | role ADMIN or MEMBER | 200 membership |
| DELETE W members/{membership_id}/ | Admin | empty | 204 |

Lists return count, next, previous and results with 20 items by default and 100 maximum. Workspace order is newest first, then descending ID. Membership order is joined_at followed by ID ascending. User summaries contain id, username, first_name and last_name. There is no workspace deletion, global account lookup or activity editing route.

Missing credentials return 401. Outsiders and foreign membership IDs receive 404. Members attempting admin actions receive 403. Invalid fields or unavailable usernames return 400. Duplicate membership and last active admin violations return 409.

## Local demonstration

After the README setup, run these from the repository root.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python backend/manage.py migrate
& $python backend/manage.py seed_workspace
& $python backend/manage.py runserver
```

The optional development command prompts privately for a new demo-only password shared by the five accounts. Use a unique local password. The command creates Nexus demo through the services, leaves existing credentials unchanged on rerun and stops on conflicting names. Use the login sequence in auth.md to check the same workspace with different accounts.

| Username | Expected access |
| --- | --- |
| demo_alice | Creator and Admin |
| demo_bob | Admin |
| demo_cara | Member |
| demo_dan | Member |
| demo_eve | Outsider, empty list and 404 on the demo workspace |

Promote demo_cara with demo_alice's token, then read the workspace again using demo_cara's original access token. The role changes immediately. Remove the membership and repeat the read to see 404. Re-adding creates a new membership ID.

## Implementation and migration sequence

1. accounts.0001 provides the custom user identity. workspaces.0001 adds workspaces and memberships. Names may repeat. The creator FK survives membership removal. The unique workspace/user pair is enforced by PostgreSQL for every writer. The reverse index supports finding the caller's workspaces.
2. activity.0001 depends on accounts and workspaces. Its database check admits only the five implemented events. Application services append events inside the same transaction. A no-op edit creates no misleading event. Logs are application-level append-only. Database administrators retain direct write access.
3. tasks.0001 creates Task and Submission. activity.0002 depends on tasks.0001 and activity.0001 and adds a nullable task FK with SET_NULL, an index on task and descending timestamp/ID, and all task actions. Existing workspace events retain a null task.
4. Under the workspace lock, removal now checks active assignments. Demotion and removal ensure that every pending submission retains an eligible reviewer. See [task lifecycle and concurrency](tasks.md).

## Why both transactions and locks matter

Atomic transactions make the membership change and its log succeed or fail together. The workspace row lock serializes competing writes so two admins cannot each rely on the other remaining an admin. Each writer rereads membership after acquiring the lock. New workspace creation has no existing row to lock and inserts the workspace, initial membership and creation event atomically.

Serializers reject invalid input before mutation. A database constraint still protects the unique pair if competing requests or other writers try to add it twice. Only the named uniqueness error is converted to duplicate_membership after rollback.

The workspace selector joins created_by and prefetches only the caller's memberships. The directory joins user. Query tests count the workspace selector and serialization separately from JWT authentication, pagination counts and Redis throttles.

```powershell
& $python backend/manage.py test backend/tests --keepdb
& $python backend/manage.py makemigrations --check --dry-run
& $python backend/manage.py migrate --check
& $python backend/manage.py spectacular --validate --fail-on-warn
```
