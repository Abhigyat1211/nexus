# Nexus 2.0 architecture

The [system overview](../README.md#how-it-works) shows the running processes. Django routes HTTP through DRF and WebSockets through Channels. PostgreSQL owns the state needed to reconstruct the task history and inbox after a restart.

## Data relationships

The diagram shows the primary relationships. Audit fields and secondary foreign keys are omitted for readability. TaskDependency stores one directed edge per prerequisite. TaskContributor retains historical participation even after reassignment.

```mermaid
erDiagram
    User ||--o{ WorkspaceMembership : joins
    Workspace ||--o{ WorkspaceMembership : grants
    Workspace ||--o{ Task : contains
    User ||--o{ Task : owns
    Task ||--o{ TaskCollaborator : includes
    User ||--o{ TaskCollaborator : assists
    Task ||--o{ TaskContributor : remembers
    User ||--o{ TaskContributor : contributed
    Task ||--o{ TaskDependency : requires
    Task ||--o{ TaskDependency : prerequisite
    Task ||--o{ TaskComment : receives
    TaskComment ||--o{ CommentMention : mentions
    Task ||--o{ Submission : attempts
    Submission ||--o{ SubmissionParticipant : snapshots
    Task ||--o{ Attachment : stores
    Attachment ||--o{ SubmissionAttachment : linked
    Submission ||--o{ SubmissionAttachment : includes
    Workspace ||--o{ ActivityLog : records
    Workspace ||--o{ ChatChannel : hosts
    ChatChannel ||--o{ ChatMessage : contains
    ChatMessage ||--o{ MessageMention : mentions
    ChatChannel ||--o{ ChannelReadState : tracks
    Workspace ||--o{ OutboxEvent : emits
    OutboxEvent ||--o{ Notification : produces
    User ||--o{ Notification : receives
    User ||--o{ NotificationPreference : configures
```

## Workflow

Blocked is derived from prerequisites. A TODO task can start once every prerequisite is approved. Members may have private blockers whose details they cannot view. Rejections preserve each attempt's notes, participants and file links.

```mermaid
stateDiagram-v2
    [*] --> TODO
    TODO --> IN_PROGRESS : Owner starts after prerequisites
    IN_PROGRESS --> SUBMITTED : Owner submits a new attempt
    SUBMITTED --> IN_PROGRESS : Independent admin rejects with feedback
    SUBMITTED --> APPROVED : Independent admin approves
    APPROVED --> [*]
```

## Two reviewers, one decision

```mermaid
sequenceDiagram
    participant A as Admin A
    participant B as Admin B
    participant API as Task services
    participant PG as PostgreSQL
    A->>API: Approve attempt 7
    API->>PG: Lock workspace, verify role, lock task and attempt
    B->>API: Reject attempt 7
    API->>PG: Wait for workspace lock
    PG-->>API: First transaction commits decision, activity and outbox
    API-->>A: 200 approved
    PG-->>API: Second transaction sees decided attempt
    API-->>B: 409 refresh task
```

[Task services](../backend/tasks/services.py) serialize writes within a workspace. [Dependency checks](../backend/tasks/dependencies.py) use the same lock so simultaneous opposite edges cannot both commit. The tradeoff is contention between independent tasks in busy workspaces.

## After commit

Dashboard keys expire after 60 seconds and are invalidated after successful writes. [Celery dispatch](../backend/events/outbox.py) leases durable events and sends jobs through Redis. A worker materializes notifications, and clients recover missed live signals from the REST inbox. [Chat](../backend/chat/services.py) uses per-channel sequence numbers and client message IDs for ordering and retries. File storage is private and separate from the web root. See the [production checklist](production.md).
