"""Shared transport and error documentation for the versioned API."""

from tasks.filters import ORDERS
from tasks.models import Priority, Status

DESCRIPTIONS = {
    "auth_csrf_retrieve": "Set the CSRF cookie and return its masked header value.",
    "auth_register_create": "Create a user and return the private summary. No session is started.",
    "auth_login_create": "Authenticate by username. Sets the refresh cookie and rotates CSRF.",
    "auth_refresh_create": "Send the refresh cookie and CSRF header with an empty body. Replaces the cookie.",
    "auth_logout_create": "Blacklist and clear the cookie. Missing or expired refresh also returns 204.",
    "auth_me_retrieve": "Return the current active user's private summary.",
    "workspaces_list": "Only current memberships are included, newest workspace first.",
    "workspaces_create": "Create a workspace and initial ADMIN membership atomically.",
    "workspaces_retrieve": "Members or admins. Includes the caller's current role.",
    "workspaces_partial_update": "Admin only. Supply name and/or description.",
    "workspaces_members_list": "Directory for members and admins. Public identities exclude email.",
    "workspaces_members_create": "Admin only. Exact active username. Role defaults to MEMBER.",
    "workspaces_members_partial_update": "Admin only. Role is required. Preserve an active admin and eligible reviewers.",
    "workspaces_members_destroy": "Admin only. Active assignments, last admin and orphaned reviews block removal.",
    "workspaces_tasks_list": "Admins see all live tasks, members only owned or collaborating tasks. Default newest first.",
    "workspaces_tasks_create": "Admin only. Assign an active member by user ID. Starts in TODO. Optional prerequisite_ids accepts up to 50 distinct live workspace tasks.",
    "workspaces_tasks_retrieve": "Visible task with its latest attempt, including rejected work.",
    "workspaces_tasks_partial_update": "At least one field. Admins edit metadata in TODO or IN_PROGRESS. "
        "Only the current assignee can edit progress_notes in IN_PROGRESS. Never combine assigned_to "
        "and progress_notes. Reassignment clears progress and retains status. Status is read-only.",
    "workspaces_tasks_destroy": "Admin only. Soft-delete unless SUBMITTED or referenced by a live dependent. Admin activity retains history.",
    "workspaces_tasks_start_create": "Assignee only. Unblocked TODO to IN_PROGRESS. Empty body.",
    "workspaces_tasks_submit_create": "Assignee only, unblocked IN_PROGRESS. Nonblank notes and another eligible admin required.",
    "workspaces_tasks_approve_create": "Independent admin only. Approve the exact pending submission. Terminal.",
    "workspaces_tasks_reject_create": "Independent admin only. Nonblank feedback on the exact attempt returns work to IN_PROGRESS.",
    "workspaces_tasks_submissions_list": "Visible task only. Attempts in newest-first order.",
    "workspaces_activity_list": "Admins see all events including deleted tasks. Members see events for live owned or collaborating tasks.",
}

ERRORS = {
    400: ("Invalid fields or query parameters", {"deadline": ["Use YYYY-MM-DD."]}),
    401: ("Invalid or missing credentials", {"code": "invalid_credentials", "detail": "Invalid username or password."}),
    403: ("Forbidden action or failed CSRF", {"code": "admin_required", "detail": "Workspace admin access required."}),
    404: ("Outside scope, missing resource or page", {"code": "not_found", "detail": "Not found."}),
    409: ("Business conflict", {"code": "submission_already_reviewed", "detail": "This submission is no longer pending."}),
    429: ("Request quota exceeded", {"code": "throttled", "detail": "Request was throttled."}),
    413: ("File too large", {"code": "file_too_large", "detail": "Maximum file size is 10 MiB."}),
    415: ("Unsupported file type", {"code": "unsupported_media_type", "detail": "Unsupported file type."}),
    503: ("Service unavailable", {"code": "quota_unavailable", "detail": "Rate limiting is temporarily unavailable."}),
}


def task_parameters():
    for name, schema, description in [
        ("search", {"type": "string"}, "Case-insensitive substring of title or description."),
        ("status", {"type": "string", "enum": Status.values}, "Exact workflow status."),
        ("priority", {"type": "string", "enum": Priority.values}, "Exact priority."),
        ("assignee", {"type": "integer", "minimum": 1}, "Admin only. User ID."),
        ("deadline_from", {"type": "string", "format": "date"}, "Inclusive lower bound."),
        ("deadline_to", {"type": "string", "format": "date"}, "Inclusive upper bound."),
        ("blocked", {"type": "boolean"}, "Has unmet prerequisites."),
        ("overdue", {"type": "boolean"}, "Before the business date and not approved."),
        ("assigned_to_me", {"type": "boolean"}, "False leaves the existing scope unchanged."),
        ("participation", {"type": "string", "enum": ["owned", "collaborating", "all_mine"]}, "Current participation."),
        ("ordering", {"type": "string", "enum": list(ORDERS), "default": "-created_at"},
         "Priority ascends LOW, MEDIUM, HIGH. ID breaks ties in the same direction."),
    ]:
        yield {"in": "query", "name": name, "schema": schema, "description": description}


def document_api(result, generator, request, public):
    components = result["components"]
    components["securitySchemes"].update({
        "csrfCookie": {"type": "apiKey", "in": "cookie", "name": "csrftoken"},
        "csrfHeader": {"type": "apiKey", "in": "header", "name": "X-CSRFToken"},
        "refreshCookie": {"type": "apiKey", "in": "cookie", "name": "refresh_token"},
    })
    components["schemas"]["ApiError"] = {
        "type": "object", "required": ["code", "detail"],
        "properties": {"code": {"type": "string"}, "detail": {"type": "string"}},
    }
    # DRF's PATCH schema defaults to all fields optional even for role-only requests.
    schemas = components["schemas"]
    schemas["MessageOutput"]["required"].remove("client_message_id")
    schemas["PatchedChannelInput"]["minProperties"] = 1
    schemas["PatchedRolePatch"]["required"] = ["role"]
    schemas["PatchedWorkspacePatch"]["minProperties"] = 1
    schemas["PatchedTaskPatch"].update(minProperties=1, **{"not": {"required": ["assigned_to", "progress_notes"]}})
    schemas["SubmissionOutput"]["properties"]["attempt_number"]["minimum"] = 1
    for key, definition in schemas.items():
        if key == "PatchedCommentInput":
            definition["required"] = ["body"]
        if key.startswith("Paginated") and "count" in definition["properties"]:
            definition["required"] = ["count", "next", "previous", "results"]
    for code, (description, example) in ERRORS.items():
        schema = {"$ref": "#/components/schemas/ApiError"}
        if code == 400:
            schema = {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "string"}}}
        response = {"description": description, "content": {"application/json": {"schema": schema, "example": example}}}
        if code == 429:
            response["headers"] = {"Retry-After": {"schema": {"type": "integer"}, "description": "Seconds to wait"}}
        components.setdefault("responses", {})[f"Error{code}"] = response

    for path, methods in result["paths"].items():
        for method, operation in methods.items():
            name = operation["operationId"]
            if name in DESCRIPTIONS:
                operation["description"] = DESCRIPTIONS[name]
            if name == "workspaces_tasks_list":
                operation["parameters"].extend(task_parameters())
            if "requestBody" in operation:
                body = operation["requestBody"]
                body["required"] = True
                ref = next(iter(body["content"].values()))["schema"]["$ref"]
                schemas[ref.split("/")[-1]]["additionalProperties"] = False
            codes = {429, 503}
            if "/auth/" in path and method == "post":
                codes.update([400, 403])
                security = {"csrfCookie": [], "csrfHeader": []}
                if "/refresh/" in path:
                    security["refreshCookie"] = []
                operation["security"] = [security]
                if "/login/" in path or "/refresh/" in path:
                    codes.add(401)
            elif "/csrf/" not in path and not path.endswith("/demo/"):
                codes.add(401)
                if "/workspaces/" in path:
                    codes.update([400, 403, 404])
                    if method != "get" and ("members/" in path or "/tasks/" in path):
                        codes.add(409)
            if "/channels/" in path and method in ("post", "patch"):
                codes.add(409)
            if "/realtime/" in path:
                codes.add(400)
            if "/notifications/" in path:
                codes.add(400)
                if "{notification_id}" in path:
                    codes.add(404)
            if path.endswith("/attachments/") and method == "post":
                codes.update([413, 415])
            if path.endswith("/download/"):
                codes.add(409)
            for code in sorted(codes):
                operation["responses"][str(code)] = {"$ref": f"#/components/responses/Error{code}"}
            if "/auth/" in path and "/me/" not in path:
                success = next(value for key, value in operation["responses"].items() if key.startswith("2"))
                if "/register/" not in path:
                    success["headers"] = {"Set-Cookie": {"schema": {"type": "string"},
                        "description": "CSRF bootstrap, rotated session cookies or refresh deletion as applicable."}}
    return result
