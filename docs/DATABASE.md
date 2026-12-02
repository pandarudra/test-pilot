# Database

SQLAlchemy 2 (async) models in `backend/app/models.py`. Migrations are managed by Alembic in `backend/migrations/`. PostgreSQL (Supabase) in production; SQLite when `DATABASE_URL` is empty.

```bash
cd backend
uv run alembic upgrade head                          # apply
uv run alembic revision --autogenerate -m "change"   # after editing models.py
uv run alembic check                                 # models and migrations in sync?
```

Enums are stored as `VARCHAR(20)` with a CHECK constraint (`native_enum=False`), which keeps migrations portable between SQLite and Postgres. All timestamps are timezone-aware UTC.

## Tables

```
projects 1─* explorations 1─* discovered_pages
projects 1─* test_cases   *─1 discovered_pages (page_id, SET NULL)
projects 1─* test_runs    1─* test_executions *─1 test_cases (SET NULL)
projects 1─* bugs         1─* test_executions (bug_id, SET NULL)
```

Deleting a project cascades to all of its rows.

Composite indexes for the list screens: `ix_bugs_project_status_seen (project_id, status, last_seen)`, `ix_test_executions_run_status (run_id, status)`, `ix_pages_project_exploration (project_id, exploration_id)`, `ix_test_cases_project_category (project_id, category)`.

### projects
| column | type | notes |
|---|---|---|
| id | int PK | internal only: never appears in a URL or API response |
| public_id | varchar(36), unique | random UUID: the only project id exposed (URLs, API fields `id` and `project_id`) |
| owner_id | varchar(64), indexed | Better Auth user id; null only for projects created before sign-in existed |
| name | varchar(200) | |
| base_url | varchar(2048) | validated by the URL guard on create |
| description | text | |
| created_at, updated_at | timestamptz | |

### explorations, test_runs (shared job columns)
`status` (queued/running/completed/failed/cancelled, indexed) · `progress` 0–100 · `current_action` · `log` JSON (last 300 lines) · `error` · `created_at` · `started_at` · `finished_at`.

- **explorations**: `project_id` FK (indexed), `pages_found`.
- **test_runs**: `project_id` FK (indexed), `test_case_ids` JSON (null = all enabled), `total`, `passed`, `failed`, `errored`, `current_test`, `current_url`, `last_screenshot`.

### discovered_pages
`project_id`, `exploration_id` FKs (indexed) · `url`, `normalized_url` (**unique per exploration**) · `title` · `page_type` · `depth` · `http_status` · JSON: `headings`, `links`, `forms` (with `fields` and `submit`), `buttons`, `inputs` (fields outside forms), `navigation`, `a11y_violations`, `console_errors`, `failed_requests` · `counts` JSON (element counts, computed when the page is saved) · `accessibility_tree` text (≤30k chars) · `screenshot_path` · `discovered_at`.

Each element in the JSON lists carries a stable CSS `selector` generated in the page, plus attributes (label, type, required, minlength/maxlength, pattern, visible, …).

### test_cases
`project_id` FK · `page_id` FK nullable · `key` (e.g. `TC-007`, **unique per project**) · `title` · `description` · `category` enum · `priority` enum · `preconditions` JSON · `start_url` · `steps` JSON (each validates as `schemas.TestStep`) · `expected_result` · `required_capabilities` JSON · `source` (`rule`/`ai`) · `enabled` · `last_status` · `created_at`.

### test_executions
`run_id` FK (indexed) · `test_case_id` FK nullable (indexed) · `test_key`, `test_title` (copied so history survives test regeneration) · `status` (passed/failed/error/skipped) · `step_results` JSON `[{index, action, description, status, detail}]` · `failed_step` · `error_message` · `final_url` · `console_errors` JSON · `network_failures` JSON · `screenshot_path` · `bug_id` FK nullable (indexed) · `duration_ms` · `created_at`.

### bugs
`project_id` FK · `run_id` FK nullable (latest run that saw it) · `test_key` · `fingerprint` (sha256 of the issue signature, **unique per project**) · `title` · `description` · `category` (indexed) · `severity` (indexed) · `status` open/resolved/ignored (indexed) · `affected_url` · `failed_step` · `reproduction_steps` JSON · `console_logs` JSON · `network_logs` JSON · `screenshot_path` · `ai_analysis` JSON · `occurrences` · `first_seen` · `last_seen`.

## Mapping to the originally requested entities

| Requested | Where it lives | Why |
|---|---|---|
| User | not implemented | No auth in the MVP (see roadmap) |
| Project, Website | `projects` (one site per project) | A separate table added nothing |
| Exploration | `explorations` | |
| DiscoveredPage | `discovered_pages` | |
| DiscoveredElement | JSON lists on `discovered_pages` | Always read with the page; never queried alone |
| TestCase, TestStep | `test_cases` + `steps` JSON | Steps are validated as a unit by Pydantic |
| TestRun, TestExecution | `test_runs`, `test_executions` | |
| Bug | `bugs` | |
| Evidence | `screenshot_path`, `console_*`, `network_*` columns; files in `STORAGE_DIR` | Large files never stored in the DB |
| Report | generated on request from the run | Always current; nothing to store |
| BrowserSession | not persisted (agent-browser session id lives only for the job) | Sessions never outlive a job |

## Supabase notes

The migration has been applied to the project's Supabase database, and the API boots and serves against it. The end-to-end suite still runs on SQLite.

`uv run main.py` applies pending migrations before starting the server.

- Use the connection string from Project Settings → Database. `statement_cache_size=0` is set for asyncpg so the transaction pooler (port 6543) can be used; it does not support prepared statements.
- `DATABASE_URL=postgresql://...` is converted to the asyncpg driver automatically.
