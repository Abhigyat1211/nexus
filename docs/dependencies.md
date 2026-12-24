# Task dependencies · Nexus 2.0 backend phase 2

A prerequisite must be APPROVED before its dependent can start. A blocked task stays TODO.
For example, if Integrate depends on API and Design, approving API alone does not release Integrate.
Approving Design next makes Integrate ready. Its owner still chooses when to start it.

## Try it in Swagger

Run from the repository root in PowerShell with the existing local PostgreSQL and Memurai configuration.

```powershell
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py test tests.test_dependencies --keepdb --noinput
.\.venv\Scripts\python.exe backend\manage.py runserver
```

Open [Swagger UI](http://127.0.0.1:8000/api/docs/). Authenticate as an Admin.
All paths below follow `/api/v1/workspaces/{workspace_id}/`. Substitute your own live task IDs.

1. Create two tasks with `POST tasks/`. Call the prerequisite A and dependent B.
2. Send `PUT tasks/{B}/dependencies/` with `{"prerequisite_ids":[42]}` if A has ID 42.
   The same optional field works during creation. PUT replaces the entire set of up to 50 IDs.
   Send an empty array to clear it. PATCH cannot change dependencies.
3. Inspect `GET tasks/{B}/dependencies/` and `GET tasks/?blocked=true`.
   The former returns up to 200 visible direct dependents and flags truncation.
   Try the reverse link on A. Expect HTTP 409 with `dependency_cycle`.
4. Inspect `GET dependency-graph/?root_task_id=42&depth=2&limit=100`.
   Edges point from prerequisite to dependent. Without a root the graph includes independent tasks.
   With a root it expands in both directions through visible tasks only, up to depth 1–5 (default 2).
   The response flags truncation above the requested node limit (maximum 200) or 1,000 edges.
5. As B's owner, try starting it before A is approved. Expect HTTP 409 with `blocked_task`.
   Complete A through start, submission and independent approval. Reload B and check the dashboard.
   The blocked count falls and B can start. A cannot be deleted while B is live
   (`task_has_dependents`). Once B starts, its prerequisites are fixed (`dependency_target_not_todo`).

## How it works

- PostgreSQL rejects duplicate edges and self-links. The workspace lock serializes competing graph edits,
  approvals and deletions. Kahn's algorithm checks the proposed active graph in O(V + E) time and space.
  Display limits never affect validation. Large graphs can hold the workspace lock longer.
- SQL EXISTS checks unmet requirements even when a Member cannot see the prerequisite.
  Only current owners and collaborators see their tasks in the Member graph. Hidden blockers contribute
  counts only. Dependency activity records counts without the other tasks' identities.
- Only an actual blocked-to-ready transition produces TASK_UNBLOCKED activity and an outbox row.
  A second transition after reblocking has its own event identity. Delivery workers are a later phase.
- Dashboard bundles use the v3 namespace to avoid reusing earlier cached shapes. Workspace and affected
  participant metrics expire after 60 seconds or are invalidated after commit. Workflow checks read PostgreSQL.
