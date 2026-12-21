# Phase 8 frontend

## Stitch screen map

The 11 HTML exports under design/stitch_nexus_neo_brutalist_task_system are visual references. Vite builds the React pages from frontend/src. No prototype scripts or CDN are needed.

| Screens | Routes | Page components |
| --- | --- | --- |
| 01–02 | /login, /register | Account |
| 03, 11 | /workspaces, /w/:id/settings | Workspaces, Settings |
| 04 | /w/:id/dashboard | Dashboard with scoped Timeline and personal tasks |
| 05, 06, 08 | /w/:id/tasks, my-tasks, approvals | Tasks and TaskFilters |
| 07 | /w/:id/tasks/:taskId and tasks/new | TaskDetail and TaskForm |
| 09, 10 | /w/:id/members, activity | Members and Activity |

The header collapses at 1150px to leave room for actual workspace names. Below 768px task and member rows become labeled cards. Dashboard metrics wrap from six to three to two columns. Workspace creation and member addition use native dialogs. Task creation keeps its existing URL and editing stays inline.

The personal dashboard displays the six metrics returned by the API and up to three recent personal tasks. Approval rows use attempt number and update time. Submission text and exact submission time come from detail. Workspace cards omit unavailable member counts and last-active times. Activity retains the supported task and action filters.

To save desktop, tablet and phone screenshots of local test fixtures set `$env:NEXUS_SCREENSHOTS="1"` before running the browser command below. Output goes to ignored frontend/test-results. Assertions check page width at 1280, 768 and 375 pixels.

## Run locally

From the repository root after [backend setup](../README.md), start Django and Vite in separate PowerShell terminals.

```powershell
.\.venv\Scripts\python.exe backend/manage.py runserver 127.0.0.1:8000
```

```powershell
npm.cmd ci --prefix frontend
npm.cmd run dev --prefix frontend
```

Open http://127.0.0.1:5173 and keep the same hostname throughout the session. Vite proxies /api to Django. In production serve the built frontend with SPA fallback for page routes and forward /api to Django on the same HTTPS origin. Keep Secure cookies enabled there.

## Follow a request

Paths below are relative to frontend/src.

- main.jsx mounts the app. context/AuthProvider.jsx shares checking, anonymous or authenticated state. routes/App.jsx guards routes and layouts/Shell.jsx provides navigation. context/WorkspaceProvider.jsx reads my_role from Django for the current workspace. Django checks permissions again on each action.
- pages/Account.jsx calls api/session.js. On reload the auth client gets masked CSRF, posts refresh with X-CSRFToken and the browser cookie, then loads /me on success. Login updates the in-memory credentials and user. The browser manages the HttpOnly refresh cookie.
- The protected Axios client sends a bearer token. Concurrent 401 responses share one refresh per tab and each request retries at most once. Other errors go to the UI. Session generations discard old responses after account changes. Logout waits for rotation and warns if revocation fails. Separate tabs can still compete to rotate a cookie.
- pages/Workspaces.jsx covers selection, creation and settings. Dashboard.jsx, Members.jsx and Activity.jsx read scoped data. Tasks.jsx shares list logic across all tasks, personal tasks and approvals. TaskForm.jsx handles create/edit. TaskDetail.jsx sends the displayed submission ID for review and refreshes on conflict.
- hooks/useList.js keeps filters and pagination in the URL. components/TaskFilters.jsx handles search and filters. hooks/useResource.js cancels obsolete reads. components/ActionForm.jsx manages pending submissions and errors. MemberPicker.jsx pages through the directory. The API makes the final eligibility check. Common.jsx contains shared controls. utils/display.js formats labels, errors and dates.
- styles/tokens.css defines the Tailwind theme. styles/base.css owns navigation, controls and auth surfaces. styles/workspace.css owns metrics, status colors, responsive tables and task detail. components/Design.jsx shares the mark, avatars and dialogs. Fonts and Material Symbols are bundled locally. Preserve keyboard focus, form labels and text statuses.

## Verification

```powershell
npm.cmd run lint --prefix frontend
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
.\.venv\Scripts\python.exe backend/manage.py test tests.browser_smoke --keepdb --noinput
```

The last command requires Chrome, free port 5187 and disposable local nexus_test. Django flushes test data even with --keepdb. backend/tests/browser_smoke.py seeds temporary accounts and runs frontend/tests/browser.mjs against live Django via Vite. Only this test shortens access lifetime to eight seconds and uses HTTP cookies. To try Edge set $env:NEXUS_BROWSER='msedge' first.

Verified locally in Chrome. Covered CSRF, reload, two expired requests sharing one refresh, role isolation, task CRUD, search, both review decisions, stale review recovery, history, activity, registration, workspace and membership changes. The logout failure check deliberately interrupted the request before retrying. ESLint, three tests in frontend/tests/session.test.js and the production build passed.

## Repeat the demo manually

1. For development fixtures run `.\.venv\Scripts\python.exe backend/manage.py seed_demo` and enter a local demo password. This creates data in nexus_dev. Use separate browser profiles for mentor_alice and mentor_cara.
2. As Alice open Mentor Engineering, create a task assigned to Cara, edit it, then search for its title. Reload and check the URL preserves the search.
3. As Cara open My tasks, start it, save notes and submit. Check that the admin queue is absent.
4. Open the submitted task in two Alice tabs. Reject with feedback in one. Have Cara resubmit. Approving from the stale tab should show a conflict and reload. Review the new attempt and verify both decisions in history.
5. Delete the approved task as Alice. Verify it disappears from Cara’s list and remains in Alice’s activity. Sign out and reload to confirm the login screen.
