# API

Base URL: `http://127.0.0.1:8080` (`PORT` in `backend/.env`). **Every endpoint except `/health` requires a signed-in user.** The browser reaches the API through the Next.js gateway at `/api/tp/<path>` (for example `/api/tp/api/projects`), which adds the signed `x-testpilot-auth` header; calling the API directly without it returns 401 (see ARCHITECTURE.md, Authentication). Interactive docs are at `/docs` (OpenAPI). Request and response models are in `backend/app/schemas.py`, and the frontend mirrors them in `frontend/lib/api.ts`.

**Project ids are random UUIDs** (`/api/projects/3f2b…`), in paths, in `ProjectOut.id`, and in the `project_id` field of explorations, runs and bugs, so they cannot be counted or guessed. An integer or malformed id is a 404. Runs, explorations, pages, test cases and bugs still use sequential integers, but every one is checked against the caller's own projects.

Errors are `{"detail": "..."}`: **401** not signed in · **404** unknown id or not yours · **409** conflicting state · **422** validation error or unsafe URL · **503** LLM/PDF unavailable.

## Pagination

Every list returns `{items, total, limit, offset}`. Use `?limit=` (1–100, default 25) and `?offset=`; anything outside those bounds is a 422. Filters apply before counting, so `total` is the number of matches. Order is stable (newest first for projects, runs, explorations; id order for pages, test cases and results).

| Endpoint | Filters |
|---|---|
| `GET /api/projects` | `search` (name or URL) |
| `GET /api/projects/{id}/explorations` | |
| `GET /api/projects/{id}/pages` | `search` (URL, title, type), `exploration_id` |
| `GET /api/projects/{id}/test-cases` | `category`, `source`, `search` (title or key). Also returns `enabled_total` and `categories` for the whole project, whatever the filters |
| `GET /api/projects/{id}/runs`, `GET /api/runs` | `finished=true` (completed or cancelled only); each run carries `project_name` |
| `GET /api/runs/{id}/executions` | `status` (passed, failed, error, skipped) |
| `GET /api/bugs` | `project_id`, `severity`, `category`, `status`, `search` |

A run no longer embeds its results: `GET /api/runs/{id}` returns the run only, and the results come from `/executions`.

## Compression and caching

- JSON and HTML over 1 KB are gzip-compressed when the client sends `Accept-Encoding: gzip`. The live-progress streams (`text/event-stream`, sent with `Cache-Control: no-transform`), images and PDFs are never compressed.
- `/evidence/*` screenshots are `Cache-Control: private, max-age=31536000, immutable` (each belongs to one run or exploration and never changes); reports are `private, no-cache`. Both carry `ETag` and `Last-Modified` and answer `If-None-Match` / `If-Modified-Since` with an empty `304`.

## Meta
| Method | Path | Returns |
|---|---|---|
| GET | `/health` | `{"status": "running..."}` |
| GET | `/api/dashboard` | `DashboardStats`: totals, passed/failed/errored/needs_review, open bugs, success rate, bugs by severity, recent activity |
| GET | `/api/settings` | `SettingsOut`: LLM configured (never the key) and whether the model is still served by the endpoint, engines + capabilities, limits, DB kind |

## Projects
| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/projects` | | `Page<ProjectSummary>` (with counts and last job statuses) |
| POST | `/api/projects` | `{name, base_url, description?, authorized: true}` | `ProjectOut` 201 · 422 if not authorized or the URL is unsafe |
| GET | `/api/projects/{id}` | | `ProjectSummary` |
| DELETE | `/api/projects/{id}` | | 204 (cancels the project's running jobs) |

## Exploration
| Method | Path | Returns |
|---|---|---|
| POST | `/api/projects/{id}/explorations` | `ExplorationOut` 202 · 409 if one is running |
| GET | `/api/projects/{id}/explorations` | `Page<ExplorationOut>` newest first |
| GET | `/api/explorations/{id}` | `ExplorationOut` |
| POST | `/api/explorations/{id}/cancel` | `ExplorationOut` · 409 if not running |
| GET | `/api/explorations/{id}/events` | **SSE**: `data: <ExplorationOut>` on change, then `event: done` |
| GET | `/api/projects/{id}/pages?exploration_id=&search=` | `Page<PageSummary>` (latest exploration by default; element counts) |
| GET | `/api/pages/{id}` | `PageOut` (full inventory, a11y tree, screenshot_url) |

## Test cases
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/projects/{id}/test-cases/generate` | `{use_ai: false, replace_existing: true}` | `GenerateResult {created, rule_based, ai_generated, ai_rejected, ai_error}` · 409 if not explored |
| GET | `/api/projects/{id}/test-cases?category=&source=&search=` | | `TestCasePage` (`Page<TestCaseOut>` plus `enabled_total`, `categories`) |
| GET | `/api/test-cases/{id}` | | `TestCaseOut` |
| PATCH | `/api/test-cases/{id}` | `{enabled}` | `TestCaseOut` |

### Test step schema (allowlist)
`{action, description?, url?, selector?, value?, key?, text?, width?, height?, match?, state?}`. Unknown fields are rejected.

| action | required |
|---|---|
| `navigate` | url (same site) |
| `click` | selector |
| `fill` | selector, value |
| `press` | key ∈ Enter, Tab, Escape, ArrowDown, ArrowUp, Space |
| `wait_for_text` | text |
| `set_viewport` | width (200–3840), height (200–3000) |
| `assert_url` | match ∈ equals/contains/not_contains/path_equals, value |
| `assert_text_visible` | text |
| `assert_element` | selector, state ∈ visible/hidden/exists/enabled/disabled |
| `assert_field_invalid` | selector (value = optional retained-input check) |
| `assert_max_length` | selector, value |
| `assert_http_ok`, `assert_no_console_errors`, `assert_no_failed_requests`, `assert_no_horizontal_overflow`, `assert_no_a11y_violations` | — |

## Test runs
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/projects/{id}/runs` | `{test_case_ids?: int[]}` (omit = all enabled) | `RunOut` 202 · 409 if running or nothing to run |
| GET | `/api/projects/{id}/runs` | | `Page<RunOut>` |
| GET | `/api/runs?finished=` | | `Page<RunOut>` across your projects |
| GET | `/api/runs/{id}` | | `RunOut` |
| GET | `/api/runs/{id}/executions?status=` | | `Page<ExecutionOut>` (step results, evidence, `bug_id`) |
| POST | `/api/runs/{id}/cancel` | | `RunOut` · 409 if not running |
| GET | `/api/runs/{id}/events` | | **SSE** `data: <RunOut>` … `event: done` |
| GET | `/api/runs/{id}/report.html?download=1` | | Self-contained HTML (screenshots inlined) |
| GET | `/api/runs/{id}/report.pdf` | | PDF · 503 if rendering fails |
| GET | `/api/runs/{id}/report.json` | | Versioned JSON report ([schema](api/REPORT_SCHEMA.md)) · 409 while queued/running |
| GET | `/api/runs/{id}/report.junit.xml` | | JUnit XML · 409 while queued/running |

## Bugs
| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/bugs?project_id=&severity=&category=&status=&search=&limit=25&offset=0` | | `Page<BugOut> {items, total, limit, offset}` |
| GET | `/api/bugs/{id}` | | `BugOut` |
| PATCH | `/api/bugs/{id}` | `{status?: open\|resolved\|ignored\|needs_review, expected_behavior?: str}` (at least one). Answering a `needs_review` item with `expected_behavior` turns it into an open bug; `ignored` means "works as intended" | `BugOut` |
| POST | `/api/bugs/{id}/analyze` | | `BugOut` with fresh `ai_analysis` · 503 if no LLM |

## Reliability fields (added 2026-12-03, all additive)
| Object | Field | Meaning |
|---|---|---|
| `RunOut` | `flaky` | Tests that failed, then passed on re-run |
| `RunOut` | `verdict` | `passed` · `failed` · `partially_failed` · `infrastructure_error` · `timed_out` · `cancelled` (or `queued`/`running`). Derived from status and counts; use it, not `status`, to gate a build |
| `RunOut.status` | `timed_out` | New value: the job hit `JOB_TIMEOUT_SECONDS`; results saved so far are kept |
| `ExecutionOut` | `status: "flaky"` | New value. Not a pass, not a confirmed defect |
| `ExecutionOut` | `attempts[]` | `{status, failed_step, error, duration_ms}` for every attempt; the first one is what the other fields describe |
| `ExecutionOut` | `reproducibility` | `reproducible` · `intermittent` · `inconclusive` · `infrastructure` · `null` (passed, or never re-run) |
| `BugOut` | `classification` | `confirmed` · `suspected` · `flaky` · `needs_clarification` · `works_as_intended`. Only a failure that reproduced on every re-run is `confirmed` |
| `BugOut` | `confidence` | 0..1 from how often the failure reproduced (never from the AI); `null` for questions |

`FLAKE_RETRIES` (default 2) sets how many times a failed test is re-run; 0 disables re-verification.

## Authentication, API tokens and scopes (added 2026-12-03, M2)
Two ways in: the web gateway's signed header (a signed-in person), or `Authorization: Bearer tp_…` (an API token). Tokens are created in **Settings → API tokens** or by the session-only endpoints below. Details: [API_TOKENS.md](API_TOKENS.md).

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/tokens` | | `TokenOut[]` (metadata only) · session only |
| GET | `/api/tokens/scopes` | | scope names and descriptions · session only |
| GET | `/api/tokens/{id}` | | `TokenOut` · session only |
| POST | `/api/tokens` | `{name, scopes[], project_id?, expires_in_days? = 90}` | `TokenCreated` 201: includes `token`, shown **once** · 409 at 50 active tokens |
| DELETE | `/api/tokens/{id}` | | `TokenOut` with `status: revoked`; the token stops working immediately |
| POST | `/api/tokens/{id}/rotate` | `{grace_hours? = 0 (max 72)}` | `TokenCreated` 201 (the replacement, shown once) · 409 if not active |

Scopes: `projects:read`, `projects:write`, `tests:read`, `tests:write`, `runs:read`, `runs:write`, `bugs:read`, `bugs:write`, `reports:read`. No admin scope. Every route's scope is in `backend/app/scopes.py`; a route not listed there is refused for tokens. A token can never manage tokens, delete a project or read `/api/settings`.

| Status | Meaning |
|---|---|
| 401 | missing/invalid/expired/revoked token (`WWW-Authenticate: Bearer`) |
| 403 | the token lacks the scope (`it needs runs:write`), or the route is session-only |
| 404 | a project-bound token asking about another project, or any foreign id |
| 429 | too many failed attempts from an address (`Retry-After: 300`), or a token over 600 requests/min (`Retry-After: 60`) |

Example (CI): `curl -H "Authorization: Bearer $TESTPILOT_TOKEN" -X POST $URL/api/projects/<uuid>/runs -H 'content-type: application/json' -d '{}'`. Exit-code semantics for pipelines: [CI_INTEGRATION.md](CI_INTEGRATION.md).

## Evidence
`GET /evidence/<path>`: screenshots referenced by `screenshot_url` / `last_screenshot_url` fields.

## Example
```bash
curl -X POST localhost:8080/api/projects -H 'content-type: application/json' \
  -d '{"name":"Staging","base_url":"https://staging.example.com","authorized":true}'
curl -X POST localhost:8080/api/projects/1/explorations
curl -N localhost:8080/api/explorations/1/events          # live progress
curl -X POST localhost:8080/api/projects/1/test-cases/generate -H 'content-type: application/json' -d '{"use_ai":false}'
curl -X POST localhost:8080/api/projects/1/runs -H 'content-type: application/json' -d '{}'
curl 'localhost:8080/api/bugs?project_id=1&status=open'
```
