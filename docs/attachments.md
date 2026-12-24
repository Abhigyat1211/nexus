# Private submission files · backend phase 3

## Run locally

From the repository root in PowerShell, with native PostgreSQL and Memurai running, use the existing .env.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py test tests.test_attachments --keepdb --noinput
.\.venv\Scripts\python.exe backend\manage.py runserver
```

Development writes private objects to the ignored `.private-files` directory at the repository root.
Tests use a separate temporary directory. Never serve either directory as static media.
Keep file backups together with the corresponding PostgreSQL backup.

## Try a review in Swagger

In [Swagger](http://127.0.0.1:8000/api/docs/) authenticate as the task owner, then start the task.
All paths below follow `/api/v1/workspaces/{workspace_id}/tasks/{task_id}/`.

1. POST `attachments/` as multipart with one `file` and one `client_upload_id`. Generate a UUID with
   `[guid]::NewGuid()` in PowerShell. Retry identical content and metadata with the same UUID.
   Reusing the UUID for changed content returns 409. Use a new UUID for a new version or after failure.
2. GET `attachments/` for unlinked drafts. GET `attachments/{id}/` for metadata. The upload response
   contains a server file ID distinct from the client retry UUID. Only READY files are selectable.
3. POST `submit/` with the selected server IDs, for example
   `{"notes":"Ready for review","attachment_ids":["e4a3870e-2833-4834-b9cd-c44c4b28fa62"]}`.
   Omit the array for a notes-only submission. Reviewers must be independent of all contributors.
4. Reject as an eligible Admin. As owner, upload a second version and resubmit using its new ID.
   GET `submissions/` shows each attempt's files. A linked file can also be reused on another attempt.
5. GET `attachments/{id}/download/` with bearer authentication. Django rechecks access and returns
   an integrity-checked download with no-store headers. DELETE `attachments/{id}/` removes only an
   unlinked draft during IN_PROGRESS, by its uploader or a workspace Admin. A linked file returns 409.

## Policy and recovery

- Current owner and collaborators can upload during IN_PROGRESS. Admin access alone grants no upload right.
  Other participants see READY files. Only uploader and Admin can inspect pending or failed drafts.
- Maximum 10 MiB per file, five files per attempt. Supported extensions are .txt, .csv, .png, .jpg,
  .jpeg, .pdf and .zip. Send matching standard MIME types. Text must be UTF-8. Archive inspection checks
  metadata and local headers without extracting entries. Nested archives and encrypted entries are rejected.
- `RATE_UPLOAD` defaults to 10/min per user. `MAX_TASK_DRAFTS` defaults to 20.
  `WORKSPACE_STORAGE_QUOTA` defaults to 1073741824 bytes. Pending reservations and files awaiting
  physical cleanup count against the quota.
- A short transaction reserves space. Disk writes, integrity verification and format checks happen outside
  locks. A second transaction checks current permissions and task state before publishing a READY file.
  Submission links and participant snapshots commit with the attempt. Removing a collaborator never rewrites history.
- Unlinked drafts expire after seven days. The [Phase 4 scheduler](notifications.md) runs maintenance hourly when active. For manual maintenance use the command below. With no flag it
  only reports candidates. Review its output before applying. It retries verification of uploads pending over
  an hour, expires unused drafts and removes terminal files or untracked opaque objects after a 24-hour grace
  period. Linked history survives soft deletion. Restore missing or corrupt linked objects from backups.

```powershell
.\.venv\Scripts\python.exe backend\manage.py reconcile_files
.\.venv\Scripts\python.exe backend\manage.py reconcile_files --apply
```

**Deployment boundary** — The local policy checks formats and SHA-256 integrity. It performs no malware scan.
Use trusted demo files only. Production file storage defaults to disabled. The optional production
adapter requires a private shared mount and clamdscan. Follow the [file release gate](production.md#file-release-gate)
before enabling it. Run one Beat scheduler and the storage worker for hourly reconciliation.
