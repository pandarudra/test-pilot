"""What each API token scope allows, and which scope every endpoint needs.

The table is the whole access-control policy for tokens, in one place, and it fails closed: an endpoint that is not
listed here is refused to every token (people signed in through the web app are not affected). A test walks every route
of the app and fails if one is missing, so a new endpoint cannot ship without a decision.

Scopes only ever narrow what the token's owner could do themselves; there is no administrator scope.
"""

SCOPES: dict[str, str] = {
    "projects:read": "See projects, pages found by exploration, and the dashboard",
    "projects:write": "Create projects and start or cancel explorations",
    "tests:read": "See test cases",
    "tests:write": "Generate and edit test cases",
    "runs:read": "See test runs, results and evidence (screenshots)",
    "runs:write": "Start and cancel test runs",
    "bugs:read": "See bugs and questions",
    "bugs:write": "Change a bug's status, answer questions, request AI analysis",
    "reports:read": "Download reports: HTML, PDF, JUnit XML and JSON",
}

SESSION_ONLY = "session"  # a signed-in person only: never a token, whatever its scopes

# (method, path template) -> scope, a tuple of alternatives (any one is enough), or SESSION_ONLY.
ROUTE_SCOPES: dict[tuple[str, str], str | tuple[str, ...]] = {
    ("GET", "/api/dashboard"): "projects:read",
    ("GET", "/api/settings"): SESSION_ONLY,  # reveals how the server is configured
    ("GET", "/api/projects"): "projects:read",
    ("POST", "/api/projects"): "projects:write",
    ("GET", "/api/projects/{project_id}"): "projects:read",
    ("DELETE", "/api/projects/{project_id}"): SESSION_ONLY,  # destroys data; not something CI should be able to do
    ("POST", "/api/projects/{project_id}/explorations"): "projects:write",
    ("GET", "/api/projects/{project_id}/explorations"): "projects:read",
    ("GET", "/api/explorations/{exploration_id}"): "projects:read",
    ("POST", "/api/explorations/{exploration_id}/cancel"): "projects:write",
    ("GET", "/api/explorations/{exploration_id}/events"): "projects:read",
    ("GET", "/api/projects/{project_id}/pages"): "projects:read",
    ("GET", "/api/pages/{page_id}"): "projects:read",
    ("GET", "/api/explorations/{exploration_id}/tree"): "projects:read",
    # A login is a person's own credential: only that person, signed in, may create, drive, see or remove it.
    ("GET", "/api/projects/{project_id}/login"): SESSION_ONLY,
    ("POST", "/api/projects/{project_id}/login/browser"): SESSION_ONLY,
    ("GET", "/api/projects/{project_id}/login/browser/screen"): SESSION_ONLY,
    ("POST", "/api/projects/{project_id}/login/browser/input"): SESSION_ONLY,
    ("DELETE", "/api/projects/{project_id}/login/browser"): SESSION_ONLY,
    ("POST", "/api/projects/{project_id}/login/save"): SESSION_ONLY,
    ("DELETE", "/api/projects/{project_id}/login"): SESSION_ONLY,
    ("GET", "/api/projects/{project_id}/analytics"): "runs:read",
    ("GET", "/api/projects/{project_id}/report.xlsx"): "reports:read",
    ("GET", "/api/runs/{run_id}/report.xlsx"): "reports:read",
    ("GET", "/api/projects/{project_id}/report.spec.ts"): "reports:read",
    ("GET", "/api/runs/{run_id}/report.spec.ts"): "reports:read",
    ("GET", "/api/test-cases/{test_case_id}/playwright"): "tests:read",
    ("POST", "/api/projects/{project_id}/test-cases/generate"): "tests:write",
    ("GET", "/api/projects/{project_id}/test-cases"): "tests:read",
    ("GET", "/api/test-cases/{test_case_id}"): "tests:read",
    ("PATCH", "/api/test-cases/{test_case_id}"): "tests:write",
    ("POST", "/api/projects/{project_id}/runs"): "runs:write",
    ("GET", "/api/projects/{project_id}/runs"): "runs:read",
    ("GET", "/api/runs"): "runs:read",
    ("GET", "/api/runs/{run_id}"): "runs:read",
    ("GET", "/api/runs/{run_id}/executions"): "runs:read",
    ("POST", "/api/runs/{run_id}/cancel"): "runs:write",
    ("GET", "/api/runs/{run_id}/events"): "runs:read",
    ("GET", "/api/runs/{run_id}/report.html"): "reports:read",
    ("GET", "/api/runs/{run_id}/report.pdf"): "reports:read",
    ("GET", "/api/runs/{run_id}/report.junit.xml"): "reports:read",
    ("GET", "/api/runs/{run_id}/report.json"): "reports:read",
    ("GET", "/api/bugs"): "bugs:read",
    ("GET", "/api/bugs/{bug_id}"): "bugs:read",
    ("PATCH", "/api/bugs/{bug_id}"): "bugs:write",
    ("POST", "/api/bugs/{bug_id}/analyze"): "bugs:write",
    ("GET", "/evidence/{path:path}"): ("runs:read", "reports:read"),
    # Managing tokens needs a signed-in person: a leaked token must not be able to mint or extend tokens.
    ("GET", "/api/tokens"): SESSION_ONLY,
    ("POST", "/api/tokens"): SESSION_ONLY,
    ("GET", "/api/tokens/scopes"): SESSION_ONLY,
    ("GET", "/api/tokens/{token_id}"): SESSION_ONLY,
    ("DELETE", "/api/tokens/{token_id}"): SESSION_ONLY,
    ("POST", "/api/tokens/{token_id}/rotate"): SESSION_ONLY,
}


def required(method: str, path: str) -> str | tuple[str, ...] | None:
    return ROUTE_SCOPES.get((method.upper(), path))
