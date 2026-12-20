# NEXUS — Technical Design Document
## Collaborative Task & Approval Management System

**FSDJ Task 3 | Proposed system design | Version 1.0 | 19 December 2026**

**Document purpose.** This document establishes how I intend to build Nexus, why I selected its architecture, how its components exchange data, and how the required database, security and system-design concepts will be demonstrated. It is a design specification, not a claim that the application is already implemented or tested.

**Primary requirements source:** FSDJ Task 3.docx, pages 1–2 (assignment brief). The implementation decisions below extend the assignment where it leaves a choice open. The diagrams are written in Mermaid, which renders in GitHub and Mermaid-enabled Markdown viewers; their accompanying explanations make the specification readable in a plain-text editor as well.

---

## 1. Executive overview

Nexus is a workspace-based collaboration application that lets teams delegate work, monitor progress and review completed deliverables before marking them approved. A workspace is a boundary for both collaboration and security. A person can be an Admin in one workspace and a Member in another. Admins manage assignments and reviews; assignees update progress and submit deliverables. A rejection returns a task to active work, retaining the feedback and previous submission.

The central problem is not merely creating a task list. The system must preserve a correct business state when requests fail, when permissions differ, and when two admins review the same submission simultaneously. I will therefore use a relational database with constraints, scoped queries, explicit workflow services, transactional changes and database row locks.

### 1.1 Scope and success criteria

| Capability | Required behaviour | Proposed release |
|---|---|---|
| Authentication | Registration, login, logout, JWT | Core |
| Workspaces | Create workspace; add and manage registered members; Admin/Member role per workspace | Core |
| Task management | Admin CRUD and assignment; assignee sees and updates assigned tasks; priority, deadline, status | Core |
| Approval | Start, submit, approve or reject with feedback; prevent unauthorized and repeat reviews | Core |
| Retrieval | Search, filtering, deterministic ordering, pagination | Core |
| Dashboard | Total, pending, completed, overdue, and assigned-to-me statistics | Core |
| Activity | Timestamped task history including assignment, progress, review and deletion | Core |
| Integration | React/Tailwind, Axios, Context, protected routes, validation and request states | Core |
| Performance and correctness | Indexes, optimized ORM reads, atomic writes, concurrency handling, constraints, RBAC, DRF throttles | All seven mandatory |
| Redis dashboard caching and OpenAPI | Cache-aside reads and invalidation; Swagger UI | Included bonuses |
| Tests and deployment | Essential automated tests, then deploy and smoke-test both layers | Planned bonuses, after core build |
| Submission file attachments | Upload and secure storage | Deferred; notes-only submissions in this release |

A successful MVP supports the entire task lifecycle with persistent history, authenticated isolation between workspaces, and a demonstrated simultaneous-review conflict. A successful extended release includes dashboard caching, documented APIs, passing automated tests, and a verified deployed application.

### 1.2 Non-goals and tradeoffs

This version is deliberately not a real-time chat system, notification platform, workflow builder or distributed microservice system. It does not include file uploads, invitation emails, account deletion, workspace deletion, subtasks, billing, OAuth, WebSockets, AI, Celery, or Kubernetes. A table is the primary task view; a read-only Kanban layout with explicit action buttons is optional after the core interface works. No drag-and-drop status changes. No permanently deleting tasks through the application.

The exact visual identity, layout refinements, typography and colors will be decided using Google Stitch. The functional navigation, data contract, permissions and screen states are determined here independently of styling.

## 2. Actors and end-to-end product behaviour

### 2.1 Roles

- **Unauthenticated visitor:** registers or logs in; cannot read workspace data.
- **Workspace Admin:** creates and configures a workspace, adds already-registered users by exact username, sets roles, manages tasks and reviews eligible submissions. Admins can also be task assignees and perform assignee actions.
- **Workspace Member:** sees the member directory and only their assigned, non-deleted tasks; starts work, saves progress notes, submits work and reads the corresponding submission history.
- **System administrator (Django staff/superuser):** operational role only. It is distinct from workspace Admin. Application endpoints do not grant additional workspace permissions solely because a user is staff.

Example: Alice creates Engineering and becomes its Admin. She adds Bob and Charlie; Bob is Member and Charlie is Admin. Alice assigns a task to Bob. Bob starts the task and submits notes. Charlie rejects it, supplying feedback. Bob improves it and submits again. Alice approves the second submission. Each transition is recorded. Bob sees his work; a member of another workspace cannot access it by guessing its ID.

### 2.2 Permission matrix

| Operation | Workspace Admin | Workspace Member | Non-member |
|---|---|---|---|
| Create workspace (authenticated globally) | Yes | Yes | Yes, if authenticated |
| View workspace and member directory | Yes | Yes | No |
| Rename workspace; add/remove/change member roles | Yes, with invariants | No | No |
| List/read active tasks | All in workspace | Assigned only | No |
| Create task or edit title/description/priority/deadline/assignee | Yes, editable states only | No | No |
| Start, save progress notes, submit | Only if assignee and valid state | Only if assignee and valid state | No |
| Read submission history | Visible task | Visible assigned task | No |
| Approve/reject | Yes, not own submission, valid attempt | No | No |
| Soft-delete task | Yes, except SUBMITTED | No | No |
| Dashboard | Workspace-wide + personal | Personal scope | No |
| Activity | All workspace events, including deleted tasks | Visible currently assigned active tasks | No |

On every protected request the backend authenticates the user, identifies the workspace, and verifies current membership. It obtains the role from the membership record, never from the request body, a frontend state variable, or a global token role claim. The UI hides invalid actions for convenience but never serves as the authorization boundary.

## 3. Technology stack and design rationale

| Layer | Selected technology | Reason |
|---|---|---|
| Client | React + Vite, JavaScript, Tailwind CSS | Component-based SPA, fast development, responsive UI |
| Client state and routing | React Router, Context API | Protected routing and shared auth/workspace state without extra global framework |
| HTTP client | Axios | Shared request/response handling, JWT headers, controlled refresh |
| Backend | Python, Django, Django REST Framework | Models, migrations, authentication integration, serializers and REST views |
| Authentication | Simple JWT + blacklist app, Django password hashing and validation | Signed expiring credentials; rotated refresh tokens; framework password handling |
| Relational persistence | PostgreSQL | FK and unique/check constraints, transactional row locking, indexes, aggregate queries |
| Cache / request quotas | Redis via Django cache backend | Fast temporary dashboard results, shared throttle counters across worker processes |
| Filtering and documentation | django-filter, drf-spectacular | Explicit filter validation and OpenAPI/Swagger contract |
| Development and delivery | Git, GitHub, optional local Docker Compose for PostgreSQL/Redis | Versioned migrations, reproducible setup, integration checks |
| UI utilities | Lucide React; Recharts only if charts help | Consistent icons and optional meaningful charts |

I will pin compatible dependency versions and commit the dependency files rather than assume unverified package version compatibility. PostgreSQL is used in development and tests for the concurrency feature; SQLite is not a substitute for locking tests. Redis does not replace the database. If future requirements justify distributed services, the module boundaries are a reasonable starting point, but the initial application is a modular monolith.

## 4. System architecture

### 4.1 High-level deployment and logical components

```mermaid
flowchart TB
  A["Browser: Admin / Member"] -->|"HTTPS, UI interactions"| R["React SPA<br/>Router, Context, components"]
  R -->|"Axios: REST / JSON, bearer access token"| G["HTTPS origin / reverse proxy"]
  G --> D["Django + DRF modular monolith"]
  D --> AUTH["Accounts / JWT / CSRF"]
  D --> W["Workspaces / membership / RBAC"]
  D --> T["Tasks / submissions / workflow services"]
  D --> L["Activity / dashboard selectors"]
  AUTH --> P[("PostgreSQL")]
  W --> P
  T --> P
  L --> P
  L <-->|"Cache-aside dashboard"| C[("Redis")]
  D <-->|"DRF throttle counters"| C
  T -.->|"Post-commit cache deletion"| C
  W -.->|"Post-commit cache deletion"| C
```

**Figure 1 — Architecture.** The browser does not communicate directly with PostgreSQL or Redis. React renders pages and requests data from DRF. DRF owns validation, business permissions and workflow logic; the database owns durable records and enforces structural integrity. Redis holds derived statistics and throttle counters only. In production, prefer one HTTPS public origin that serves the built React application and proxies /api/ to Django, keeping cookie and CSRF configuration simple.

### 4.2 Backend module boundaries and request pipeline

```mermaid
flowchart LR
  UI["React page"] --> API["URL routing + DRF view"]
  API --> A["Authentication / throttle / permission"]
  A --> S["Input serializer"]
  S --> B{"Read or write?"}
  B -->|"Read"| Q["Selector: scoped queryset / aggregate"]
  B -->|"Write"| V["Service: locks, role and state checks, atomic mutations"]
  Q --> O["ORM"]
  V --> O
  O --> P[("PostgreSQL")]
  P --> RESP["Output serializer / HTTP response"]
  V -.->|"After commit"| CACHE[("Redis invalidation")]
  RESP --> UI
```

**Figure 2 — Request processing.** Views translate HTTP into application operations. Serializers define accepted input and response shapes, validate individual fields, and never allow unrestricted status or ownership writes. Service functions own multi-model mutations, locked authorization and business rules. Selectors/querysets own reusable scoped reads and query optimization. View-level permission checks are followed by exact resource checks; write services re-check under the lock to prevent changes occurring between authorization and mutation.

Proposed backend modules:

| Django app/module | Responsibility |
|---|---|
| config | Settings (dev/prod/test), root URL routing, ASGI/WSGI |
| accounts | Custom user, JWT cookie adapter, auth services and serializers |
| workspaces | Workspace, membership, scoped permissions, role and membership service |
| tasks | Task and Submission models; selectors, serializers, filtering, lifecycle and review services |
| activity | Append-only ActivityLog, scoped read endpoint, internal logging helper |
| dashboard | SQL aggregates, cache wrapper, cache key generation/invalidation |
| common | Pagination, API exceptions, error mapping and shared helpers |

### 4.3 Data flow at a glance

1. The user enters credentials. The backend checks them and returns an access token plus a refresh cookie.
2. React fetches the user and available workspaces, then opens a selected workspace.
3. API requests carry bearer access tokens; the requested workspace is obtained from the URL and checked against membership.
4. A GET request returns only visible task rows and read-model data.
5. A POST/PATCH/DELETE request affecting workspace data coordinates validation, changes and logging in one transaction.
6. After a successful commit, cached derived statistics are invalidated.
7. The client updates or refetches affected data and renders the latest authoritative result.

## 5. Relational database design

### 5.1 Entity-relationship diagram

```mermaid
erDiagram
  USER ||--o{ WORKSPACE : creates
  USER ||--o{ WORKSPACE_MEMBERSHIP : belongs_through
  WORKSPACE ||--o{ WORKSPACE_MEMBERSHIP : contains
  WORKSPACE ||--o{ TASK : owns
  USER ||--o{ TASK : creates
  USER ||--o{ TASK : assigned_to
  TASK ||--o{ SUBMISSION : attempts
  USER ||--o{ SUBMISSION : submits
  USER |o--o{ SUBMISSION : reviews
  WORKSPACE ||--o{ ACTIVITY_LOG : records
  TASK |o--o{ ACTIVITY_LOG : concerns
  USER ||--o{ ACTIVITY_LOG : performs
  USER {
    bigint id PK
    string username UK
    string email UK
    string password
    boolean is_active
  }
  WORKSPACE {
    bigint id PK
    string name
    bigint created_by FK
    datetime created_at
  }
  WORKSPACE_MEMBERSHIP {
    bigint id PK
    bigint workspace_id FK
    bigint user_id FK
    string role
    datetime joined_at
  }
  TASK {
    bigint id PK
    bigint workspace_id FK
    bigint created_by FK
    bigint assigned_to FK
    string status
    string priority
    date deadline
    int submission_version
    datetime approved_at
    datetime deleted_at
  }
  SUBMISSION {
    bigint id PK
    bigint task_id FK
    int attempt_number
    bigint submitted_by FK
    string decision
    bigint reviewed_by FK
    datetime submitted_at
    datetime reviewed_at
  }
  ACTIVITY_LOG {
    bigint id PK
    bigint workspace_id FK
    bigint task_id FK
    bigint actor_id FK
    string action
    json details
    datetime created_at
  }
```

**Figure 3 — ER diagram (abbreviated columns).** User and Workspace have a many-to-many relationship implemented through Membership, because the relationship itself has attributes (role and joined date). Each task belongs to exactly one workspace, has one creator and one assignee, and can have many submission attempts over time. Each attempt retains its own notes and review. Logs reference a workspace and optionally a task; the actor remains attributable. Cardinalities describe persistent history, not the rule that active assignments must be current members. The complete column definitions follow.

### 5.2 Data dictionary

All primary keys are BIGINT-style Django BigAutoField IDs; foreign keys refer to primary keys. Internal timestamps are timezone-aware and stored consistently in UTC. The product uses Asia/Kolkata as its initial configurable business timezone for calendar-deadline comparisons. API datetimes use ISO 8601 with timezone; date-only deadlines use YYYY-MM-DD. Strings are trimmed where appropriate.

**User (accounts.User, AbstractUser)**

| Field | Type / nullability | Purpose and constraints |
|---|---|---|
| id | BigAutoField, PK | Stable identity |
| username | Char(150), unique, required | Django username; exact case-sensitive lookup/login |
| email | EmailField, required, unique | Trim and normalize lowercase; enforce database functional uniqueness for case variants |
| password | Django password field | Framework password hash, never serialized |
| first_name, last_name | Char(150), blank allowed | Display name (fallback username) |
| is_active, is_staff, is_superuser | Boolean | Account status and operational administration |
| date_joined, last_login | DateTime; last_login nullable | Framework account metadata |

Start with the custom user model and AUTH_USER_MODEL before initial migrations. Registration explicitly validates passwords, uses create_user/set_password, and does not accept staff or system-role fields. Username is the login identifier. Email is not a public member-directory field. No account-hard-delete endpoint.

**Workspace**

| Field | Type / nullability | Purpose and constraints |
|---|---|---|
| id | BigAutoField | PK |
| name | Char(120), required | Human-readable, not globally unique |
| description | Text, blank | Workspace purpose |
| created_by | FK User, PROTECT | Original creator |
| created_at, updated_at | DateTime, required | Creation and last modification |

The creator and initial Admin membership are created atomically. No hard delete through the application.

**WorkspaceMembership**

| Field | Type / nullability | Purpose and constraints |
|---|---|---|
| id | BigAutoField | PK used by membership endpoints |
| workspace | FK Workspace, CASCADE | Which workspace |
| user | FK User, PROTECT | Who belongs |
| role | Char enum ADMIN/MEMBER, default MEMBER | Workspace-specific authorization |
| joined_at | DateTime, required | When membership was created |

Database unique constraint (workspace_id, user_id); role check constraint. Member removal deletes only the membership, not the user or historic attributable records. A workspace must retain at least one Admin. Avoid changes that leave pending self-authored admin submissions without an eligible reviewer. Do not remove users with active assigned tasks (TODO, IN_PROGRESS, SUBMITTED) until those tasks are reassigned where allowed or resolved. Re-add creates a new membership, with historical attribution still linked to User.

**Task**

| Field | Type / nullability | Purpose and constraints |
|---|---|---|
| id | BigAutoField | PK |
| workspace | FK Workspace, CASCADE | Tenant boundary |
| created_by | FK User, PROTECT | Creator |
| assigned_to | FK User, PROTECT, required | Assignee; must be current active user and workspace member when assigned |
| title | Char(200), required | Task name |
| description | Text, blank | Work instructions |
| progress_notes | Text, blank | Assignee's latest progress update |
| priority | Char enum LOW/MEDIUM/HIGH, default MEDIUM | Priority |
| status | Char enum TODO/IN_PROGRESS/SUBMITTED/APPROVED, default TODO | Current workflow state |
| deadline | Date, required | Last calendar day work is due |
| submission_version | PositiveInteger, default 0 | Counter of attempts issued; increment only on submission |
| created_at, updated_at | DateTime | Audit and ordering |
| approved_at | DateTime, nullable | Set on final successful approval |
| deleted_at | DateTime, nullable | Non-null means soft deleted |

Status and priority check constraints; version nonnegative; approved_at must be non-null exactly when status is APPROVED. Soft deletion removes a row from normal task queries/metrics without destroying its history. Prevent deletion of SUBMITTED tasks. Admins edit metadata/reassign only TODO or IN_PROGRESS; reassigning preserves state and clears current progress_notes (tracked in log, prior submissions retained). Reassignment never directly changes a workflow status. An assignee may update progress_notes while IN_PROGRESS, even if the assignee is an Admin. Explicit actions, not generic PATCH status, control transitions. Dates before today are allowed to represent real overdue work; ISO date validation remains mandatory.

**Submission**

| Field | Type / nullability | Purpose and constraints |
|---|---|---|
| id | BigAutoField | PK; exact ID required for review |
| task | FK Task, CASCADE | Parent task |
| attempt_number | PositiveInteger, required, >=1 | Sequence within task |
| submitted_by | FK User, PROTECT | Actual assignee at submission |
| notes | Text, required, nonblank | Completed-work explanation (no file upload) |
| decision | Char enum PENDING/APPROVED/REJECTED, default PENDING | Review state |
| feedback | Text, blank initially | Required when rejected; optional on approval |
| reviewed_by | FK User, PROTECT, nullable | Admin who made decision |
| submitted_at | DateTime, required | Attempt timestamp |
| reviewed_at | DateTime, nullable | Decision timestamp |

Unique (task_id, attempt_number); conditional unique (task_id) where decision=PENDING. Decision enum/check, attempt positive, reviewer and reviewed_at both null for PENDING and both present for a final decision, reviewer differs from submitter, rejected feedback nonblank after trimming (service enforces trimmed nonblank). Pending attempts cannot be edited or withdrawn; every new submission creates a new row. Approved tasks are terminal so at most one approved attempt is expected; add a conditional unique (task_id) where decision=APPROVED as structural defense. The row and Task status are updated together in a service. The database conditional constraints do not independently prove all cross-row workflow invariants.

**ActivityLog**

| Field | Type / nullability | Purpose and constraints |
|---|---|---|
| id | BigAutoField | PK |
| workspace | FK Workspace, CASCADE | Tenant boundary |
| task | FK Task, SET_NULL, nullable | Related task for task events |
| actor | FK User, PROTECT | Actor identity |
| action | Char enum | Allowed event type |
| details | JSONField, default object | Small structured event metadata |
| created_at | DateTime, required | Immutable event time |

Action vocabulary: WORKSPACE_CREATED, WORKSPACE_UPDATED, MEMBER_ADDED, MEMBER_ROLE_CHANGED, MEMBER_REMOVED, TASK_CREATED, TASK_UPDATED, TASK_ASSIGNED, TASK_STARTED, TASK_SUBMITTED, TASK_APPROVED, TASK_REJECTED, TASK_DELETED. A task created with an assignee creates TASK_CREATED and TASK_ASSIGNED events within the same transaction. A reassignment creates TASK_ASSIGNED and a TASK_UPDATED event only when non-assignment metadata also changes. Store task title snapshot, changed field values or explicit from/to IDs, attempt ID/number and status changes, where relevant. Do not store passwords, tokens or unnecessary personal data. For progress notes or rejection feedback, include only that content if needed by visible task authors/reviewers; the authoritative notes live in Task/Submission. No API modifies or deletes logs. Admin log views can include deleted task history; Members only see events for currently visible tasks. This is application-level append-only history, not a cryptographically tamper-proof audit system.

### 5.3 Invariants: database vs application

| Rule | Enforcement |
|---|---|
| Valid references | FKs and configured deletion policy |
| No duplicate workspace membership | Unique database constraint + conflict handling |
| Unique case-normalized email | Normalization + functional unique constraint |
| Allowed roles/status/priority/decisions | Model choices, serializer and database checks |
| Only one pending/approved attempt per task | Conditional unique database constraints |
| Attempt numbers unique and increasing | Unique pair + version increment under transaction |
| Approval timestamp/reviewer metadata consistent | Row check constraints + service |
| Assignee belongs to same workspace and is active | Service checks in transaction |
| At least one active Admin; no orphan review | Membership service under workspace lock |
| Task status agrees with current submission | Atomic lifecycle service; tests |
| Every successful mutation has its activity event(s) | Atomic service; rollback on logging failure |

Cross-row constraints like membership and task/submission consistency cannot be expressed by a simple row-level CHECK. All application write paths, including administrative tools and seed commands, must respect the service contract. Restrict direct Django admin mutation of domain models rather than offering a bypass. Out-of-band SQL/database administrators can still violate application-level invariants; this design assumes privileged operators are controlled.

## 6. Workflow and business services

### 6.1 Task finite-state machine

```mermaid
stateDiagram-v2
  [*] --> TODO: Admin creates task
  TODO --> IN_PROGRESS: Assignee starts
  IN_PROGRESS --> IN_PROGRESS: Assignee saves notes / admin edits or reassigns
  TODO --> TODO: Admin edits or reassigns
  IN_PROGRESS --> SUBMITTED: Assignee submits new attempt
  SUBMITTED --> APPROVED: Eligible admin approves exact pending attempt
  SUBMITTED --> IN_PROGRESS: Eligible admin rejects with feedback
  APPROVED --> [*]: Terminal workflow
  note right of SUBMITTED
    Metadata edits, reassignment and deletion blocked.
  end note
```

**Figure 4 — State machine.** Soft deletion is an orthogonal flag, not a fifth workflow status. Only Admins may delete a non-submitted task; normal reads exclude it. A rejected submission stays rejected as a historic attempt while the task returns to IN_PROGRESS. A second submission receives a new attempt number and ID.

| Current state | Action | Allowed actor | Result |
|---|---|---|---|
| New | create | Admin | TODO, attempt counter 0 |
| TODO | start | Current assignee | IN_PROGRESS |
| IN_PROGRESS | save progress notes | Current assignee | IN_PROGRESS |
| TODO / IN_PROGRESS | metadata edit or reassign | Admin | Same status |
| IN_PROGRESS | submit notes | Current assignee | SUBMITTED + new PENDING attempt |
| SUBMITTED | approve exact pending attempt | Other Admin | APPROVED + attempt APPROVED |
| SUBMITTED | reject exact pending attempt with feedback | Other Admin | IN_PROGRESS + attempt REJECTED |
| TODO / IN_PROGRESS / APPROVED | delete | Admin | deleted_at set, existing status retained |

Every other transition fails. An Admin cannot approve or reject their own attempt; if the only Admin is also assignee, submission is blocked with a clear conflict until another active Admin joins. Role changes or removals that would make a currently pending self-authored submission unreviewable also fail. This two-person review policy is a proposed product rule, not an explicit additional assignment requirement.

### 6.2 Approval sequence and concurrency guarantee

```mermaid
sequenceDiagram
  actor A as Admin A
  actor B as Admin B
  participant S as Django service
  participant P as PostgreSQL
  participant C as Redis
  A->>S: POST approve(submission_id=52)
  S->>P: BEGIN; lock workspace, task, attempt 52
  B->>S: POST approve(submission_id=52)
  S->>P: B waits for workspace lock
  S->>P: Check current role, state, pending attempt
  S->>P: Update attempt and task; insert activity
  S->>P: COMMIT (locks released)
  S-->>C: Invalidate dashboard keys after commit
  S-->>A: 200 approved
  P-->>S: B obtains lock and rereads state
  S->>P: Attempt already reviewed, ROLLBACK
  S-->>B: 409 conflict; UI refreshes
```

**Figure 5 — Competing approvals.** The same logic handles approve vs reject and two rejects. A transaction alone is insufficient: both requests might otherwise read PENDING before either writes. PostgreSQL row locks force the second request to validate the newly committed state. The review must include submission_id, not merely the task ID. If a rejected task is resubmitted as attempt 53, an old request targeting 52 cannot accidentally approve 53.

Pseudocode (design, not production implementation):

```text
atomic transaction:
  lock Workspace by id (must exist)
  re-check caller's active membership and role
  lock visible, non-deleted Task within that workspace
  lock Submission for task and requested submission_id
  verify task is SUBMITTED and exact attempt is current PENDING
  verify caller is ADMIN and not submitted_by
  verify feedback if rejecting
  update submission decision, reviewer, feedback, reviewed_at
  update task status and approved_at as applicable
  append exactly one TASK_APPROVED or TASK_REJECTED event
  schedule dashboard invalidation on successful commit
return response only after committed mutation
```

Workspace existence/membership failure: 404. Forbidden role/self-review: 403. A nonexistent or foreign attempt: 404. Previously reviewed or no longer-current attempt: 409. Missing invalid feedback: 400. Submission, task and log updates roll back together if anything fails. Do not catch IntegrityError inside a broken atomic block; translate expected conflicts outside it.

**Lock order:** workspace row → task row(s), ascending ID when multiple → submission row(s), ascending ID. Membership modification validates membership and related pending tasks after locking the workspace; all task creates, updates, reassignment, workflow actions, member changes and soft deletes in a workspace use the same first lock. Workspace creation has no existing row to lock, so creates both records in one transaction. Avoid unrelated network/cache work while locks are held. The coarse workspace lock serializes concurrent writes across a workspace, which simplifies correct membership checks and is acceptable for a small student-project scope. It may reduce throughput for large teams; future work could use narrower locks with a proven consistent ordering.

### 6.3 Other atomic write examples

- **Workspace creation:** insert workspace, creator ADMIN membership and creation log; roll back all if one fails.
- **Task creation:** verify assigned user is active, belongs to workspace; create TODO and both events; schedule dashboard invalidation.
- **Submit:** lock and recheck current assignee/IN_PROGRESS; check an eligible reviewer exists; increment submission_version; insert attempt with matching number; set task SUBMITTED; log; commit.
- **Reassignment:** lock and validate assignee membership, editability; clear current progress notes, preserve immutable submission history, retain status, log old/new assignee, invalidate old/new/administrator stats.
- **Membership:** prevent duplicate additions and last-admin removal. Validate active assignments and eligibility for pending reviews before changing membership.
- **Soft delete:** lock and validate not SUBMITTED, mark deletion time and log; omit from normal task and dashboard queries.

## 7. Auth, security and isolation

### 7.1 Authentication sequence

```mermaid
sequenceDiagram
  participant U as Browser / React
  participant A as Auth API
  participant D as Django / PostgreSQL
  U->>A: GET /auth/csrf/
  A-->>U: CSRF cookie + masked CSRF token
  U->>A: POST /auth/login/ with credentials + X-CSRFToken
  A->>D: Authenticate hashed password, active account
  D-->>A: Valid user
  A-->>U: Access token JSON + HttpOnly refresh cookie
  U->>A: GET /auth/me/ with Bearer access
  A-->>U: User data
  Note over U,A: Access expires
  U->>A: POST /auth/refresh/ with cookie + CSRF header
  A->>D: Validate refresh; rotate and blacklist old token
  A-->>U: New access JSON and refresh cookie
  U->>A: POST /auth/logout/ with cookie + CSRF header
  A->>D: Blacklist available valid refresh token
  A-->>U: 204; clear cookie
```

**Figure 6 — Authentication lifecycle.** Registration returns a public user summary; login establishes the session. Access tokens last 10 minutes and live in React memory, not browser localStorage. Refresh lasts 7 days per rotation; it is an HttpOnly cookie and is never included in a JSON response. Its expiry is extended by rotation under this design (no absolute session cap in MVP). Simple JWT blacklist app records rotated/invalidated refresh tokens. Use a dedicated signing key from environment secrets, and require HTTPS/Secure cookies in production. Use host-only refresh cookie, SameSite=Lax, path /api/v1/auth/; clear it using matching cookie attributes. In local development only, Secure may be disabled for HTTP.

### 7.2 CSRF and CORS

Because browsers automatically attach refresh cookies, simply using JWT is not sufficient. Explicitly protect login, registration, refresh and logout with Django CSRF validation, including when DRF views are otherwise exempt from middleware's normal enforcement. Use a CSRF bootstrap GET /auth/csrf/ that calls the framework token generator, sets a CSRF cookie and returns the masked token. The client holds the masked token in memory and sends X-CSRFToken on those POSTs; if CSRF token is rotated on login, return the updated masked token and update client state. Use no-store responses for token endpoints. Never disable CSRF to get the frontend working.

Prefer same-origin production deployment, with Vite dev proxy /api to Django for local development. If using separate same-site origins, configure explicit CORS allowed origins, allowed headers, credentialed requests and CSRF trusted origins; never use wildcard credentialed CORS. Avoid unrelated cross-site hosts unless deliberately redesigning cookie policy and testing browser restrictions. Ordinary authenticated business endpoints use Authorization: Bearer access token (not the refresh cookie); refresh endpoints use the cookie, not the access token. Apply sanitization/escaping and avoid rendering raw user-controlled HTML.

### 7.3 Client session management

On first load, auth status starts "checking"; fetch CSRF bootstrap and try refresh once, then /me. After login, keep access in memory and populate AuthContext. Axios attaches access to protected API calls. A shared in-flight refresh promise coalesces simultaneous expired-token responses in one SPA instance; replay an eligible 401 request at most once after refresh. Do not retry login, refresh, logout, validation errors, forbidden requests, or generic network failures. Use a separate auth Axios client to avoid interceptor loops. On refresh failure, clear in-memory auth and workspace state and redirect to login. Check cancellation/logout generation before applying late responses. Separate browser tabs can still race rotation; MVP does not promise cross-tab coordination; handle failed refresh gracefully rather than silently keeping a revoked session.

Logout calls backend with current cookie and CSRF token, clears frontend state and redirects. Expired/missing refresh is treated as already logged out (204, clear cookie); valid refresh is blacklisted. A previously issued bearer access token normally remains valid until expiry; logout does not immediately revoke all issued access tokens. Active account and workspace checks on each API request still apply. If logout fails due to network/service error, do not claim server session was revoked; offer retry.

### 7.4 Access-control boundaries

For all nested workspace URLs, membership comes first. Build a base queryset scoped by workspace_id and deleted_at null; Members additionally filter assigned_to=request.user. Then resolve task_id from that queryset, not a bare global primary key lookup. Resolve attempt from that task. List endpoints, detail endpoints, search, dashboards, activity and submission history all follow identical visibility rules. Return 404 for nonexistent/out-of-scope resources; return 403 when a visible resource exists but the action is not allowed; 401 for absent or invalid bearer credentials. Membership changes are effective on future requests without waiting for expiry because role is queried from PostgreSQL. Never trust UI route protection or accept user-supplied actor, creator, workspace, status, reviewed_by, submission_version or timestamps.

### 7.5 API throttling and defensive configuration

| Scope | Proposed starting rate | Identity |
|---|---|---|
| Login | 10/min | IP |
| Registration | 5/min | IP |
| Refresh | 30/min | IP |
| General authenticated API | 120/min | User |
| Workflow writes (start/submit/approve/reject) | 30/min | User, alongside general |
| CSRF bootstrap, logout | Sensible separate anonymous limit if required | IP |

Configure DRF throttles on appropriate views using shared Redis-backed Django cache; return 429 with Retry-After when available. Rates are initial design parameters, not measured production capacity. Configure trusted reverse proxy/IP interpretation correctly; never trust arbitrary forwarding headers. DRF's built-in cache counters are approximate under concurrency and are not a guarantee against brute force or denial-of-service. HTTPS, secure settings, restricted hosts/origins, no committed secrets, safe errors, and upstream protection are also necessary. Dashboard cache failures degrade to PostgreSQL; production-sensitive throttles should not silently bypass quotas if Redis is unavailable: return a controlled 503 for affected endpoints and monitor/recover the service (or explicitly configure a separate resilient quota store).

## 8. REST API contract

**Base URL:** /api/v1/ — trailing slash conventions throughout. Convention W = /api/v1/workspaces/{workspace_id}/, T = W + tasks/{task_id}/. All IDs are numeric. JSON accepted/returned unless status 204. Authentication endpoints set/read cookies as indicated; protected endpoints use bearer access. API design version 1 includes 26 product operations (HTTP method + path), including the CSRF bootstrap; schema/docs are auxiliary.

### 8.1 Authentication (6 operations)

| Method | Path (relative to /api/v1/) | Request | Success |
|---|---|---|---|
| GET | auth/csrf/ | None | 200 {csrf_token}, cookie |
| POST | auth/register/ | username, email, password, first_name?, last_name?; CSRF | 201 private user summary, no session |
| POST | auth/login/ | username, password; CSRF | 200 access, user, csrf_token; refresh cookie |
| POST | auth/refresh/ | refresh cookie + CSRF, no token in body | 200 access; rotated cookie |
| POST | auth/logout/ | refresh cookie + CSRF | 204, clear cookie |
| GET | auth/me/ | Bearer access | 200 private user summary |

Private user summary: id, username, email, first_name, last_name. Public user summary used in workspace/task data: id, username, first_name, last_name (no email). Login uses a generic invalid-credentials response; never returns refresh token JSON. Register success does not implicitly log in.

### 8.2 Workspace and membership (8 operations)

| Method | Relative path | Actor | Request / success |
|---|---|---|---|
| GET | workspaces/ | Authenticated | 200 paginated user workspaces, include my_role |
| POST | workspaces/ | Authenticated | name, description? → 201 workspace; caller ADMIN |
| GET | W | Member/Admin | 200 workspace, my_role |
| PATCH | W | Admin | name?, description? → 200 updated workspace |
| GET | W members/ | Member/Admin | 200 paginated membership directory |
| POST | W members/ | Admin | username, role (default MEMBER) → 201 membership |
| PATCH | W members/{membership_id}/ | Admin | role → 200 membership |
| DELETE | W members/{membership_id}/ | Admin | 204; enforce invariants |

A workspace response: id, name, description, created_by (public user), created_at, updated_at, my_role. Membership response: id, user (public user), role, joined_at. POST member matches an existing active registered user by exact username. Do not expose a global user-search endpoint or allow membership against a foreign workspace; duplicate membership or invariant violation returns 409. Return a generic validation error for an unavailable username, avoiding unnecessary account information. No invitation or workspace delete endpoint.

### 8.3 Task and workflow (10 operations)

| Method | Relative path | Actor | Request / success |
|---|---|---|---|
| GET | W tasks/ | Member/Admin scoped | Filters and page → 200 paginated tasks |
| POST | W tasks/ | Admin | title, description?, assigned_to, priority?, deadline → 201 task |
| GET | T | Member/Admin scoped | 200 task detail |
| PATCH | T | Admin / assignee | Explicit role/state fields only → 200 task |
| DELETE | T | Admin | 204 soft delete |
| POST | T start/ | Assignee | Empty body → 200 task |
| POST | T submit/ | Assignee | notes → 201 {task, submission} |
| POST | T approve/ | Eligible Admin | submission_id, feedback? → 200 {task, submission} |
| POST | T reject/ | Eligible Admin | submission_id, feedback → 200 {task, submission} |
| GET | T submissions/ | Member/Admin scoped | 200 paginated attempts, newest first |

PATCH metadata fields allowed for Admin only in TODO/IN_PROGRESS: title, description, priority, deadline, assigned_to. progress_notes allowed only for current assignee when IN_PROGRESS. An Admin who is also assignee has both capabilities, but reject a request combining reassignment and progress_notes to avoid ambiguity about authorship. Use explicit serializer fields, reject unsupported keys, empty PATCH bodies and invalid types; no endpoint accepts status as writable.

### 8.4 Dashboard and activity (2 operations)

| Method | Relative path | Actor | Success |
|---|---|---|---|
| GET | W dashboard/ | Member/Admin | 200 {scope, as_of_date, summary, assigned_to_me} |
| GET | W activity/ | Member/Admin | 200 paginated activity, newest first; optional task_id/action filters |

Auxiliary endpoints: GET /api/schema/ (OpenAPI JSON/YAML as configured), GET /api/docs/ (Swagger UI). Protect docs appropriately in production or publish only deliberately. Optional deployment health endpoints are operational and not part of the product API count.

### 8.5 Representative JSON payloads

Create task:

```json
{
  "title": "Prepare database schema",
  "description": "Design models and keys for approval tracking.",
  "assigned_to": 7,
  "priority": "HIGH",
  "deadline": "2026-12-23"
}
```

Task detail (list uses same base fields but can omit detail-only progress_notes and current_submission):

```json
{
  "id": 21,
  "workspace": 3,
  "title": "Prepare database schema",
  "description": "Design models and keys for approval tracking.",
  "progress_notes": "Relationships finalized.",
  "created_by": {"id": 2, "username": "alice", "first_name": "Alice", "last_name": ""},
  "assigned_to": {"id": 7, "username": "bob", "first_name": "Bob", "last_name": ""},
  "priority": "HIGH",
  "status": "SUBMITTED",
  "deadline": "2026-12-23",
  "is_overdue": false,
  "submission_version": 2,
  "current_submission": {
    "id": 52, "task": 21, "attempt_number": 2,
    "submitted_by": {"id": 7, "username": "bob", "first_name": "Bob", "last_name": ""},
    "notes": "Revised schema and diagrams ready.",
    "decision": "PENDING", "feedback": "",
    "reviewed_by": null,
    "submitted_at": "2026-12-19T10:00:00Z",
    "reviewed_at": null
  },
  "created_at": "2026-12-18T08:00:00Z",
  "updated_at": "2026-12-19T10:00:00Z",
  "approved_at": null
}
```

current_submission is the most recent attempt, null if none; it may be REJECTED when the task returns to IN_PROGRESS. Include it only on detail and write responses, resolving pending ID from authoritative response before review. Response never exposes deleted rows on normal endpoints. Submit body: {"notes":"..."}; review body: {"submission_id":52,"feedback":"Clear and correct."}. Rejection feedback must be meaningful nonblank text. An example activity payload contains id, workspace, task (ID or null), actor (public user), action, details (object), created_at. For TASK_REJECTED, details may include task_title, submission_id, attempt_number, from_status and to_status.

### 8.6 Lists, filters and error protocol

All collection endpoints return page-number envelopes of the form:

```json
{"count": 0, "next": null, "previous": null, "results": []}
```

This example is an empty list; a nonempty page places serialized task or other collection objects in results and supplies next/previous links as appropriate. Support page (>=1), page_size (default 20, max 100). Use a deterministic tiebreaker ID for every order. Invalid filter/sort inputs produce 400; out-of-range page follows DRF's 404 convention. Use allowlisted filters and ordering; never pass arbitrary database column names directly from query params.

Task list query parameters: search (case-insensitive title/description), status, priority, assignee (Admin only; Members use own scope), deadline_from, deadline_to, overdue=true/false, assigned_to_me=true/false (true restricts to caller, false means no extra restriction), ordering=created_at|-created_at|deadline|-deadline|priority|-priority (priority mapped by explicit HIGH > MEDIUM > LOW rank; ascending LOW→HIGH), page, page_size. Default newest created_at then ID descending. Example: GET /api/v1/workspaces/3/tasks/?status=SUBMITTED&ordering=deadline&page=1. Workspace list order newest/id; membership joined_at/id; activity and submissions newest date/id. Member's query may never broaden scope. Admin approval queue is simply task list filtered on SUBMITTED.

Use consistent HTTP status semantics:

| Status | Meaning |
|---|---|
| 200 / 201 / 204 | Successful read/update, creation, empty successful deletion/logout |
| 400 | Invalid fields, malformed payload, missing required feedback |
| 401 | Invalid/missing access or invalid login/refresh credential |
| 403 | Authenticated actor forbidden on visible resource, or CSRF failure |
| 404 | Nonexistent or out-of-scope resource; inaccessible membership/task; invalid page |
| 409 | Duplicate membership, stale or invalid transition, last-admin or assignment conflict |
| 429 | Throttled (Retry-After where available) |
| 503 | Temporary unavailable dependency for security-critical endpoint |
| 500 | Unexpected error; generic external message, detailed internal logging only |

Business error shape: {"code":"submission_already_reviewed","detail":"This submission has already been reviewed."}. Validation uses DRF field errors, e.g. {"feedback":["This field may not be blank."]}. Define stable codes for conflict and permission cases. Do not leak foreign task existence or internal stack traces. Client maps field errors and general errors separately.

## 9. Dashboard, database performance and caching

### 9.1 Dashboard definitions (single source of metric truth)

Only non-deleted tasks visible within the selected workspace are considered. An Admin summary includes the workspace's active tasks; a Member summary includes only their assigned active tasks. "assigned_to_me" always summarizes the current caller's assigned tasks, even for an Admin. This is not a cross-workspace dashboard. "Active" here means not soft deleted, including approved.

| Metric key | Definition |
|---|---|
| total | Count of all visible non-deleted tasks |
| pending | Status in TODO, IN_PROGRESS, SUBMITTED |
| completed | Status APPROVED |
| overdue | deadline strictly before business-local today AND status != APPROVED |
| awaiting_approval | Status SUBMITTED |
| completion_rate | 100 × completed / total, rounded to one decimal; 0 when total=0 |

Pending and completed partition total. Overdue is an overlapping subset of pending (including submitted tasks); adding overdue to total would double count. A task due today is not overdue. Approved tasks cannot become overdue. "Tasks assigned to me" also links to the actual paginated task list with assigned_to_me=true, not just a metric.

Example response for an Admin:

```json
{
  "scope": "WORKSPACE",
  "as_of_date": "2026-12-19",
  "summary": {"total": 18, "pending": 11, "completed": 7, "overdue": 3, "awaiting_approval": 2, "completion_rate": 38.9},
  "assigned_to_me": {"total": 4, "pending": 3, "completed": 1, "overdue": 1, "awaiting_approval": 0, "completion_rate": 25.0}
}
```

For Member, scope is PERSONAL and identical personal data populates summary and assigned_to_me. Generate metrics in PostgreSQL using conditional COUNT with filtered aggregate expressions over a scoped queryset instead of fetching all tasks and counting in Python. Compute completion_rate from the counts. Use the same overdue predicate for metrics and task list filtering. Return the exact date used for each aggregation.

### 9.2 Database indexes

An index is an auxiliary data structure that helps find or order rows without scanning the whole table. Indexes speed relevant reads but cost storage and additional write work. I will implement indexes corresponding to query shapes, review actual generated SQL/EXPLAIN, and avoid adding them blindly.

| Table and index | Query served |
|---|---|
| Task (workspace_id, status) WHERE deleted_at IS NULL | Active status filters and pending/approval subsets |
| Task (workspace_id, deadline) WHERE deleted_at IS NULL | Deadline ranges and overdue dashboard |
| Task (workspace_id, assigned_to_id) WHERE deleted_at IS NULL | Member visibility / My Tasks |
| Task (workspace_id, created_at DESC, id DESC) WHERE deleted_at IS NULL | Default newest task listing |
| Membership UNIQUE (workspace_id, user_id) | Scope lookup and duplicate prevention |
| Membership (user_id, workspace_id) | Workspaces belonging to current user |
| Submission UNIQUE (task_id, attempt_number) | Ordered attempt lookup and sequence protection |
| Submission conditional unique by task for PENDING and APPROVED | Integrity and pending-attempt lookup |
| ActivityLog (workspace_id, created_at DESC, id DESC) | Newest activity within workspace |
| ActivityLog (task_id, created_at DESC, id DESC) | History scoped to a task |

Declare named indexes and constraints via migrations. PostgreSQL partial indexes exclude soft-deleted tasks from these access paths. Workspace is first in composite task indexes because ordinary queries always constrain the workspace. Django normally indexes foreign keys; inspect generated DB indexes before creating redundant single-column indexes. Ordinary B-tree indexes are not expected to accelerate arbitrary case-insensitive substring search like "%schema%"; basic search is acceptable for MVP. If data grows, measure and consider PostgreSQL trigram indexes separately. Do not claim query complexity or speed without measuring database plans on a representative dataset.

### 9.3 ORM optimization (avoid N+1)

If a task list loads creator and assignee lazily, 20 rows could trigger many individual queries. Use select_related for single-valued FK/one-to-one relationships via joins: Task created_by and assigned_to (workspace only if serialized data needs it); Workspace created_by; Membership user; Submission submitted_by/reviewed_by; ActivityLog actor/task as needed. Use prefetch_related / Prefetch for multi-valued relationships where the representation actually consumes them: e.g., a workspace detail/internal selector that includes a member collection, or a task detail selector for latest attempt/history if needed. Use a carefully bounded latest-attempt lookup, not an unbounded history prefetch on every paginated task row; history has its own endpoint. Demonstrate both query techniques with actual relevant selectors and a test, for example prefetch the narrow reverse membership relation for a list of visible workspaces when the serializer includes the caller's my_role. Use a filtered Prefetch to retrieve only current user's membership into a dedicated attribute, never serialize all memberships.

```mermaid
flowchart LR
  V["Visible task queryset"] --> F["Filter workspace / assignee / active"]
  F --> O["Search, filters, deterministic sort"]
  O --> E["Pagination (20 default)"]
  E --> J["FK joins: creator, assignee"]
  J --> S["Serialize bounded page"]
  R["Workspace list"] --> P["Prefetch caller memberships only"]
  P --> WS["Serialize my_role without N+1"]
```

**Figure 7 — Optimized reads.** In Django, querysets are lazy, so joins, filters, order and slicing are composed before evaluation; diagram illustrates responsibilities, not literal SQL evaluation order. Measure query count for 1 vs 20 rows (auth, membership and pagination count queries add a constant overhead). Verify serializers do not accidentally perform per-row lookups and keep database transaction locks on write paths separate from wide joined read queries.

### 9.4 Cache-aside design

```mermaid
flowchart TD
  R["GET dashboard"] --> A["Verify current membership and scope in PostgreSQL"]
  A --> K["Build workspace or personal key including business date"]
  K --> H{"Redis cache hit?"}
  H -->|"Yes"| X["Return cached counts"]
  H -->|"No / cache unavailable"| Q["Query scoped PostgreSQL aggregate"]
  Q --> S["Set key with 60s TTL when available"]
  S --> X
  W["Successful task / membership write"] --> TX["Atomic update + activity log"]
  TX --> COM["PostgreSQL commit"]
  COM --> I["on_commit: invalidate affected keys"]
  FAIL["Rolled-back write"] -.-> N["No invalidation callback"]
```

**Figure 8 — Derived dashboard data.** Redis is checked only after database membership authorization. The service uses two distinct cache shapes, one workspace-wide for authorized Admins and one personal per user. Role and scope are not inferred from a cached response.

- Key format: nexus:v1:dashboard:w:{workspace_id}:all:{YYYY-MM-DD}; nexus:v1:dashboard:w:{workspace_id}:u:{user_id}:{YYYY-MM-DD}. Cache only one metric object per key, not the combined response or user information. Include the business date to prevent midnight reuse of yesterday's overdue definition.
- On miss, compute via PostgreSQL, then store with TTL 60 seconds. For an Admin retrieve all + personal; for Member use personal result twice. Avoid cache lookup for an unauthorized scope, even if the key exists.
- After any task mutation including creation, notes, start, submit, approve, reject, deadline edit, reassignment or delete, invalidate current-day workspace key and affected old/new assignee keys using transaction.on_commit. On member/role changes invalidate current-day workspace and affected user keys, including removed/demoted users. Date keys expire naturally; if commit crosses midnight clear both mutation and callback dates. Never delete a broad wildcard cache namespace for small writes.
- Catch and log cache read/write/delete connectivity errors in dashboard wrapper; durable mutations still succeed. Do not include Redis inside the SQL transaction or roll back committed SQL because a cache deletion failed. Distinguish the stricter security-critical throttle policy in §7.5. If the entire shared Redis service is down, the authenticated general throttle can return 503 before a dashboard request reaches its DB fallback. Database fallback applies when dashboard caching is unavailable but request throttling can still run; use a separate resilient throttle store later if dashboard availability during a Redis outage is important.
- A reader could compute the pre-commit result and populate it after invalidation, and invalidation can fail. TTL limits the lifetime of an individual stale entry, not a strict global staleness guarantee. Dashboard counts may be briefly stale; the task detail and approval eligibility always read authoritative DB state, never cached stats. If demonstrating strict invalidation races later, add versioned cache generations or coordinated reads rather than pretending cache-aside is linearizable.

## 10. Frontend functional architecture and navigation

### 10.1 Navigation map and screen responsibilities

```mermaid
flowchart TD
  P["Public routes"] --> L["Login"]
  P --> R["Register"]
  L --> A{"Authenticated?"}
  A -->|"No"| L
  A -->|"Yes"| W["Workspace selector / create"]
  W --> C["Workspace shell: role from API"]
  C --> D["Dashboard"]
  C --> M["My tasks: both roles"]
  C --> AT["All tasks: Admin"]
  C --> AP["Approval queue: Admin"]
  C --> MD["Members: both, manage Admin"]
  C --> AC["Activity: scoped"]
  C --> SE["Settings: Admin"]
  M --> DT["Task detail / submission history"]
  AT --> DT
  AP --> DT
```

**Figure 9 — Functional site map.** Workspace shell supplies navigation and current workspace context. An Admin sees the extra controls. My Tasks is a scoped view using the same task list components. Approval Queue filters SUBMITTED. Task detail contains context-dependent actions, rejection feedback and history. Unauthenticated users see login/register; authenticated users without workspace see create/select.

| Route | Page requirements |
|---|---|
| /login, /register | Accessible labeled fields, validation, submit busy/error states |
| /workspaces | User's accessible workspaces; create; empty state |
| /w/:workspaceId/dashboard | Metric cards, personal section, link to filtered lists |
| /w/:workspaceId/tasks | Admin list with search, filters, pagination, task create/edit/delete |
| /w/:workspaceId/my-tasks | Assignee-specific task list, same filter controls except role-restricted ones |
| /w/:workspaceId/tasks/:taskId | Title, description, people, status, deadline, progress, actions, paginated attempt history |
| /w/:workspaceId/approvals | Admin review queue; jump to task/attempt detail; prevent self-review |
| /w/:workspaceId/members | Directory; Admin add/change/remove; clear invariants feedback |
| /w/:workspaceId/activity | Timeline, event/time/actor and optional action/task filters |
| /w/:workspaceId/settings | Admin workspace metadata editing |
| Fallback / unauthorized | 404/403 appropriate UI, navigation to available workspace |

Optional Kanban view mirrors the existing list data as columns without arbitrary drag-and-drop mutations, and must retain pagination or explicitly fetch bounded pages. No color scheme, layout pixels or illustration choices are mandated here. Render a simple neutral component skeleton initially, then apply the approved Google Stitch references to React/Tailwind components.

### 10.2 React component and state structure

```mermaid
flowchart TD
  APP["App / React Router"] --> AUTH["AuthProvider: user, access, session state"]
  AUTH --> GUARD["ProtectedRoute"]
  GUARD --> WS["WorkspaceProvider: id, data, my_role"]
  WS --> SHELL["Workspace layout"]
  SHELL --> PAGES["Pages: dashboard, lists, detail, members, activity"]
  PAGES --> CMP["Reusable forms, table, filters, status badge, dialog, pagination"]
  PAGES --> HOOKS["Feature hooks / local request and form state"]
  HOOKS --> AX["Axios API clients"]
  AUTH --> AX
  AX --> API["DRF API"]
```

**Figure 10 — Client composition.** Context API is suitable for identity and selected workspace shared across multiple routes. Local component state handles modal/form inputs and request status. URL search params store task filters and page, so navigation links and browser back work. Avoid a giant Context that stores every task and refetches globally. Use abort/cancellation or request IDs for stale data: when workspace or query changes, cancel old requests and do not apply late data. Debounce search by approximately 400 ms; reset page to 1 when filters change. On mutation success refetch the relevant task/detail/list/dashboard/activity data, update cache-local state as needed, and render the server result rather than guessing next status. On 409, refresh authoritative data and explain stale action.

The frontend must show initial loading, empty workspace/empty lists, request failure with retry, field validation errors, success feedback, disabled action in-flight, no-permission and not-found cases. Keep disabled actions understandable; server remains authoritative. Use semantic labels, keyboard navigation, accessible focus in dialogs, status text in addition to color, and responsive tables/cards. Confirm deletion and consequential review actions; rejection requires feedback. Do not display raw JWTs, secret data or internal errors.

### 10.3 Proposed repository

```text
nexus/
  README.md
  .gitignore
  .env.example
  compose.yaml                 # optional local Postgres + Redis
  docs/
    technical-design.md
    api-notes.md
  backend/
    manage.py
    requirements.txt
    config/
      settings/                # base, dev, prod, test
      urls.py
    accounts/                 # models, serializers, views, urls, CSRF/JWT
    workspaces/               # models, permissions, selectors, services, APIs
    tasks/                    # models, state machine/services, filters, APIs
    activity/
    dashboard/
    common/                   # exceptions, pagination
    tests/                    # cross-module integration and concurrency
  frontend/
    package.json
    package-lock.json
    src/
      api/                    # axios clients and domain calls
      context/                # Auth, Workspace
      routes/
      layouts/
      pages/
      components/
      hooks/
      utils/
      styles/
```

Each backend app can use tests under its own package; keep cross-app scenarios under backend/tests. Use a management seed command that calls approved services, creates non-sensitive demo data and can be rerun safely in local/test environments. Do not commit development secrets, virtualenvs, build artifacts or database credentials. Document all env var names but no real values.

## 11. Validation and release readiness

The first objective is to validate mandatory business correctness even before polishing UI. Use the real PostgreSQL and Redis where relevant. Swagger and manual API experiments are useful early, but they are not automated regression testing.

### 11.1 Automated acceptance scenarios

| Area | Positive case | Negative / edge case |
|---|---|---|
| Auth | Register → login → refresh → logout | Duplicate email/case, weak password, wrong password, no CSRF, expired and blacklisted refresh, no JWT |
| Workspace | Creator becomes Admin, add user, promote member | Duplicate membership, outsider lookup, remove last admin, remove active assignee, orphan pending review |
| RBAC | Admin all, Member assigned only | Guess another workspace/task/attempt ID; member cannot edit metadata or review; staff alone not privileged |
| Task CRUD | Admin assigns valid member; edit To Do/In Progress | Foreign assignee, invalid priority/status, mass assignment, soft-deleted reads and invalid pending delete |
| Workflow | Start → submit → reject → resubmit → approve | Wrong state, non-assignee, self-review, blank rejection, old attempt, repeat approval, single-admin self-submit |
| Concurrency | Two admins review same attempt in separate DB connections | Exactly one success and one conflict; one final decision/log; approve/reject race |
| Transactions | Successful review and event commit | Force log error; task/submission state and log all roll back, no on_commit invalidation |
| Query count | Fixed query overhead on 1 vs 20 tasks/members/logs | Detect per-row N+1 serializer queries; verify filtered prefetch |
| Dashboard | Count status/date correctly, empty rate=0 | Due today vs overdue, approved not overdue, cache key scope and midnight separation, reassignment/delete invalidation |
| Throttle | Requests under quota work | Repeated auth/workflow returns 429; Redis dependency policy tested |
| Integration | Browser login, reload, complete workflow | 401 refresh once, logout failure, 403/404/409 handling, loading/empty/network states |

Use DRF APITestCase/APIClient for typical API tests; use real independent PostgreSQL connections and TransactionTestCase (or equivalent integration test without outer TestCase transaction) for row locking, synchronize concurrent workers with a barrier, use timeouts and always close connections. Assert final Task/Submission/ActivityLog rows, not merely HTTP responses. For on_commit tests use the framework callback capture utilities or real commit. Use a separate test cache namespace. Document exact test commands and output; no claim of passing tests before execution.

### 11.2 Demo walkthrough

1. Register Alice, Bob, Charlie and Dana. Create Engineering as Alice; add Bob (MEMBER), Charlie (ADMIN); create a different workspace as Dana.
2. Create task with HIGH priority and deadline, assign Bob; Alice sees all, Bob sees own, Dana sees no Engineering data.
3. Bob starts, updates notes, submits attempt 1. Observe status and dashboard/activities.
4. Charlie rejects with feedback. Bob sees rejection and resubmits as attempt 2.
5. Submit two concurrent reviews for attempt 2 from Alice and Charlie; verify one 200 and one 409 and exactly one final event.
6. Show stale attempt 1 cannot be approved, no duplicate event. Demonstrate workspace isolation and invalid role action.
7. Show paginated filtered task list, query count evidence, indexes, constraints and Redis miss/hit/invalidation. Open Swagger.
8. Run regression test suite, then show deployment URL if deployment has actually been completed.

### 11.3 Deployment topology and operational checklist

```mermaid
flowchart LR
  B["Browser"] -->|"HTTPS"| H["Public origin / reverse proxy"]
  H -->|"SPA assets + history fallback"| F["React production build"]
  H -->|"/api/ requests"| S["Django application workers"]
  S -->|"Private connection"| P[("Managed / hosted PostgreSQL")]
  S -->|"Private connection"| R[("Managed / hosted Redis")]
  CI["GitHub / release steps"] --> M["Build, test, migrate, deploy"]
  M --> F
  M --> S
```

**Figure 11 — Target production topology.** Hosting provider is deliberately undecided; deployment will follow a verified local version. Prefer same-origin UI and API and private DB/cache network connections. If separate hosting domains are selected, implement and test the cookie/CORS/CSRF topology explicitly before release.

- Python dependencies, JS lockfile, env configuration, production static build and migration commands documented.
- Required secrets: DJANGO_SECRET_KEY, JWT_SIGNING_KEY, database connection values (e.g. DATABASE_URL), REDIS_URL; host/origin/trusted proxy config; debug false. No secrets in Git or frontend bundles.
- HTTPS, secure cookies, allowed hosts, correct proxy settings, CSRF protection; no debug traceback. Run Django deployment checks and review findings.
- Apply migrations via controlled release process, not on every worker simultaneously; provision database backups and a restore procedure.
- Run an app server (e.g., Gunicorn for WSGI) behind TLS proxy, ensure SPA fallback does not serve index.html for missing API routes. Provide health/readiness checks without secrets. Monitor logs, 5xx, throttle dependency and DB/cache connection failures.
- Use a post-deployment smoke test for authentication cookies, refresh, cross-workspace denial, task workflow, activity, dashboard and Swagger where enabled. If no deployment yet, mark it as pending, not completed.

## 12. What I have learned and how I will apply it

The learning goal is to understand the system, not simply generate syntactically correct code. The project connects frontend concepts from prior tasks, backend foundations, and new database/system-design topics. This table identifies the conceptual explanation and practical proof I intend to demonstrate. Testing, file handling and deployment mastery are not claimed.

| Concept | Meaning in simple terms | Application and evidence in Nexus |
|---|---|---|
| React components, props, state | UI elements and data that trigger rendering | Reusable task table, form, modal, status label, loading states |
| Effects and async HTTP | Synchronize UI with external data and manage async responses | Fetch on workspace/filter change, cancel stale requests, handle Promise errors |
| React Router / Context | Navigate pages and share selected state | Auth and workspace context, protected/nested role-aware routes |
| Axios / REST / JSON | Client-server request-response contract | Central API clients, HTTP methods, status handling, retry logic |
| Django MTV / ORM / migrations | Application objects mapped to durable relational structure | Custom user, six domain tables, versioned schema |
| DRF serializers/views | Validate input and map HTTP to controlled operations | Separate create/update/action serializers and scoped queries |
| Authentication vs authorization | Identity vs permission to perform an action | JWT identifies; WorkspaceMembership authorizes |
| JWT expiry and rotation | Short-lived proof and longer-lived renewal credential | In-memory access; refresh cookie, rotation, blacklist, CSRF |
| Relational data modeling | Entities, relationships, cardinalities, normalized history | User-workspace through Membership; Task 1:N Submission |
| Database indexes | Auxiliary structures for efficient lookup | Composite partial task indexes, EXPLAIN evidence |
| Query optimization | Reduce repeated/unnecessary database calls | select_related, filtered prefetch_related, pagination, conditional aggregate |
| ACID and transactions | Changes commit together or roll back | Status, attempt and activity in one atomic unit; failure test |
| Concurrency and locking | Coordinate competing requests to avoid inconsistent outcomes | Workspace→task→submission locks and revalidation, stale attempt check |
| Unique/check/FK constraints | Database enforces structural correctness even if app validation fails | Membership uniqueness, attempts, one pending/approved, valid enums |
| RBAC and tenant scoping | Access based on role in a resource boundary | Admin vs Member, resource-scoped lists and actions, negative tests |
| Rate limiting | Limit request volume by identity | Redis-backed DRF scoped throttles; 429 demonstration |
| Cache-aside/invalidation | Cache derived reads and remove outdated values on writes | Scoped dashboards, date-aware keys, TTL and on_commit callback |
| API documentation | Machine-readable API contract and explorer | drf-spectacular OpenAPI schema, Swagger UI |
| Testing (to learn/practice) | Evidence that behaviours survive mistakes and future changes | API, constraints, query count, concurrent review, rollback tests |
| Deployment (partially learned; to practice) | Operate application outside local machine | Secure config, migration, DB/cache, HTTPS, smoke test |
| File handling (deferred) | Secure storage and retrieval of uploaded files | Not in release 1; no file model/storage strategy implemented |

## 13. Mandatory requirement traceability

| Assignment's mandatory concept | Design location | Demonstration target |
|---|---|---|
| Database indexing | §9.2, Task/Activity/Membership migrations | Show named indexes, filtered task plan |
| Query optimization | §9.3, selectors | Verify select_related + prefetch_related in relevant queries and query-count tests |
| Transactions | §6.2–6.3 | Force activity failure and observe no partial review |
| Concurrency handling | §6.2, exact attempt ID and locks | Simultaneous competing reviews, one final event |
| Constraints | §5.2–5.3 | Duplicate membership rejected by DB, pending attempt uniqueness, check/FK violations |
| RBAC | §2.2, §7.4 | Cross-workspace, member object scope and unauthorized action negative cases |
| API rate limiting | §7.5 | Authentication/workflow quotas and 429 |

Every functional assignment requirement is represented in §§1, 2, 6–10. Redis and Swagger are designed; testing and deployment are planned; file uploads remain explicitly deferred. No benchmark, test-pass claim, or deployment URL is supplied before implementation.

## 14. Implementation order and decision record

1. Establish repo, environment, PostgreSQL/Redis and migrations for user model.
2. Implement registration/session contract, then workspaces/membership and RBAC.
3. Implement task schemas, scoped CRUD, state transitions, exact-attempt review and activity logs.
4. Implement filtering/pagination, indexes/query optimization, dashboard, Redis, throttles and OpenAPI.
5. Run critical backend tests and demo requests. Freeze/export schema before frontend integration.
6. Specify/approve Google Stitch UI references using functional screen map; build React auth, workspace shell and API-connected pages. It is also safe to draft Stitch concepts in parallel with Steps 1–4.
7. Integrate error states, run browser scenarios and regression tests, deploy and smoke-test. Optional Kanban only after core features.

**Design choices beyond the assignment:** PostgreSQL; modular monolith; six domain models; member-only assigned scope; add registered users; soft delete; self-review prohibited; progress_notes explicitly editable by in-progress assignee; reassignment preserves status and clears current progress notes; applicant submits distinct attempts; no workspace delete; 60s derived cache and proposed rate limits; date-based deadlines in initial Asia/Kolkata business timezone; memory access token plus cookie refresh/CSRF bootstrap; table-first UI. These choices are intentional for integrity, maintainability and achievable project scope.

**Limitations/tradeoffs:** single-workspace write lock reduces same-workspace write concurrency; dashboard cache can be briefly stale; refresh rotation across tabs is not fully coordinated; logout does not instantly revoke existing access token; role/task cross-row rules require controlled service writes; no attachment storage, real-time updates, global dashboard, or production-scale rate-limit guarantees. Package versions, hosting provider, final UI colors and detailed visual design will be finalized later.

## 15. Technical references and reading points

- Assignment: FSDJ Task 3.docx, pp. 1–2 (requirements and bonuses).
- Django, [Database transactions](https://docs.djangoproject.com/en/5.2/topics/db/transactions/) — atomic transaction boundaries, commit callbacks.
- Django, [QuerySet API](https://docs.djangoproject.com/en/5.2/ref/models/querysets/) — select_for_update, select_related, prefetch_related.
- Django, [Constraints reference](https://docs.djangoproject.com/en/5.2/ref/models/constraints/) — database check and unique constraints.
- Django, [CSRF how-to](https://docs.djangoproject.com/en/5.2/howto/csrf/) — CSRF token acquisition and request headers.
- Django REST Framework, [Throttling](https://www.django-rest-framework.org/api-guide/throttling/) — scoped throttles and non-atomic counter limitations.
- Simple JWT, [Settings](https://django-rest-framework-simplejwt.readthedocs.io/en/stable/settings.html) — token lifetimes, rotation, blacklist configuration. Cookie transport and explicit CSRF enforcement are custom integration choices, not automatic defaults.
- PostgreSQL, [Indexes](https://www.postgresql.org/docs/current/indexes.html) — read-performance and maintenance tradeoffs.
- drf-spectacular, [Documentation](https://drf-spectacular.readthedocs.io/en/latest/) — schema generation; custom cookie/CSRF behaviours must be documented explicitly.

**End of technical design.**
