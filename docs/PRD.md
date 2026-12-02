# TestPilot AI — Product Requirements Document

Status: MVP implemented (see [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)). Last updated 2026-12-01.
Related: [ARCHITECTURE.md](ARCHITECTURE.md) · [DATABASE.md](DATABASE.md) · [API.md](API.md) · [BROWSER_ENGINE.md](BROWSER_ENGINE.md) · [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md)

## 1. Product overview

TestPilot is an autonomous browser-based QA tool. Give it a website URL and it:

1. explores the site in a real, isolated browser and builds an inventory of pages, links, forms, inputs, buttons, menus and the accessibility tree;
2. plans test cases — deterministic rules always, plus an optional LLM for journeys and edge cases;
3. executes the tests in the browser with deterministic assertions;
4. turns failed assertions into classified, de-duplicated bugs with screenshots, console logs, network logs and reproduction steps;
5. optionally asks an LLM to explain each bug from the recorded evidence;
6. produces an HTML/PDF report.

## 2. Problem statement

Small teams ship web changes without a QA engineer. Writing and maintaining end-to-end suites (Playwright, Cypress) is expensive, so regressions such as broken links, JavaScript errors, failing API calls, missing validation and layouts that break on phones reach users. Existing "AI testing" tools often let a model declare success without proof.

## 3. Product vision

*Give TestPilot a website. It discovers what to test, performs the tests, finds what is broken, captures proof and tells developers what needs fixing.*

Principle: **the AI plans and explains; the deterministic engine executes and verifies.** No test passes and no bug exists without browser evidence.

## 4. Target users

- Developers at small companies and agencies who own a site and have no dedicated QA.
- QA engineers who want a fast smoke/regression baseline before writing scripted suites.
- Freelancers handing over a site who want a defect report.

## 5. User personas

| Persona | Context | Needs |
|---|---|---|
| **Asha, full-stack dev (5-person startup)** | Deploys a marketing site and app weekly | One click to catch broken links, JS errors, failed APIs before customers do |
| **Marco, QA engineer (agency)** | Tests many client sites | Fast inventory of a new site, reproducible bug reports he can forward |
| **Lena, freelancer** | Delivers sites to clients | A shareable PDF report proving the site works on phone and desktop |

## 6. User stories

- As a developer, I create a project with my site URL and confirm I am authorized to test it.
- As a developer, I start an exploration and watch pages being discovered live.
- As a QA engineer, I review discovered pages with their forms, fields, buttons, links and accessibility tree.
- As a developer, I generate test cases, read their steps, and disable ones I do not want (e.g. forms that send real email).
- As a developer, I run all enabled tests (or a selection) and watch progress, the current test and the latest screenshot live.
- As a developer, I see each failure as a bug with severity, category, reproduction steps, screenshot, console and network logs.
- As a developer, I get an AI explanation separating confirmed facts from hypotheses, with fix suggestions.
- As a freelancer, I download the run report as HTML or PDF.
- As a developer, I mark bugs resolved/ignored; a resolved bug that fails again reopens automatically.

## 7. Functional requirements

| ID | Requirement |
|---|---|
| F1 | Projects: create (with explicit authorization), list, view, delete. |
| F2 | URL validation with SSRF protection at project creation and before every job. |
| F3 | Bounded exploration: same-site BFS, page/depth limits, URL normalization, query-string de-duplication, duplicate-content detection, skip files and destructive-looking links. |
| F4 | Page inventory: URL, title, page type, HTTP status, headings, links, forms + fields, buttons, standalone inputs, navigation menus, accessibility tree, axe violations, console errors, failed requests, screenshot. |
| F5 | Rule-based test generation: page health, navigation, empty-form submission, invalid email, max length, valid submission (disabled by default), buttons, responsive (375/768 px), accessibility. |
| F6 | AI test generation (optional) with strict validation: allowlisted actions, selectors must exist in the page inventory, same-site navigation only. |
| F7 | Test execution in one isolated browser session per run, with deterministic assertions and per-step results. |
| F8 | Distinguish `failed` (app defect) from `error` (automation/infrastructure) and `skipped` (engine lacks a capability). |
| F9 | Bug detection from failed assertions only; classification (functional, ui, navigation, network, validation, accessibility, performance) and severity (critical/high/medium/low); de-duplication by issue signature; reopen on regression. |
| F10 | AI failure analysis from stored evidence, with confirmed facts vs hypotheses and confidence. |
| F11 | Background jobs with progress, logs, cancellation, timeouts, concurrency limit; live updates over Server-Sent Events. |
| F12 | Reports: self-contained HTML (screenshots embedded) and PDF. |
| F13 | Dashboard: totals, pass/fail, success rate, open bugs by severity, recent activity. |
| F14 | Settings view (read-only) showing AI provider status, engines and limits. |

## 8. Non-functional requirements

- **Truthfulness**: never report a pass without a passing assertion; never invent AI output; show "not configured" instead of placeholders.
- **Security**: SSRF guard, DNS pinning, prompt-injection fencing, action allowlist, no shell interpolation (see §16).
- **Low footprint**: runs on a laptop with ~2 GB free disk: system Chrome, SQLite by default, no Redis/Docker required.
- **Resilience**: browser sessions always closed; idle sessions self-terminate after 15 min; jobs interrupted by restart are marked failed.
- **Performance**: on the dev machine the 6-page fixture site explores in ~3 s, and the full end-to-end test (explore + 34 tests + reports) finishes in under a minute.
- **Accessibility**: UI uses semantic landmarks, labelled controls, visible focus, `aria-current`, `aria-live` logs.

## 9. Feature specifications

**Exploration** — `CRAWL_MAX_PAGES` (default 15) and `CRAWL_MAX_DEPTH` (2). URLs are normalized (lower-case host, default ports removed, fragment and query dropped, trailing slash trimmed). Pages whose title + headings + links + forms + text match an earlier page are skipped (`/` vs `/index.html`). Links ending in file extensions or containing `logout`, `delete`, `remove`, `unsubscribe`, … are never followed. Page type is classified as login, signup, contact, search, form, listing or content.

**Test generation (rules)** — per page: health check; up to 8 internal-link navigation tests (each destination tested once per project); per form: empty submission, invalid email (asserts the bad value is still in the field, which proves no reload/submit), max-length, valid submission (disabled because it sends real data); up to 6 non-form button tests; mobile + tablet overflow tests for the first 8 pages; an axe accessibility test.

**Test generation (AI)** — receives a compact inventory (≤10 pages) inside an `<untrusted_website_data>` fence; returns up to 15 tests; each is validated by `validate_ai_test` and rejected with a reason if it breaks a rule.

**Execution** — desktop viewport 1280×800, clear observations, open start URL, wait for `readyState=complete`, run steps, stop at first failure; collect final URL, console errors, same-site failed requests and a screenshot for every test.

**Assertions** — `assert_url` (equals/contains/not_contains/path_equals), `assert_text_visible`, `assert_element` (visible/hidden/exists/enabled/disabled), `assert_http_ok` (Navigation Timing `responseStatus`), `assert_no_console_errors`, `assert_no_failed_requests` (same-site, favicon ignored), `assert_no_horizontal_overflow` (reports widest offending element), `assert_field_invalid` (HTML validity or `aria-invalid`; optional retained-value check), `assert_max_length`, `assert_no_a11y_violations` (serious/critical axe-core), `assert_no_bad_text` (`undefined`, `NaN`, `[object Object]`, `{{ }}`, placeholder text), `observe` + `assert_effect` (a click changed the URL, DOM, form values, stored data or network traffic), `observe` + `assert_no_success_feedback` (an empty or invalid form must not produce a "thank you / sent" message), `assert_text_absent`.

**Needs your answer** — when the engine cannot tell a defect from intent (a button that changes nothing; an AI-proposed expectation that is not met) the execution ends `needs_review` and a `needs_review` item is created instead of a bug. It carries a proposed behavior; the owner either describes the expected behavior (it becomes an open bug) or marks it "works as intended" (future runs pass). The HTML/PDF report lists these in a "Questions for you" section.

**Deeper exploration** — safe buttons are clicked and, when `EXPLORE_SUBMIT_FORMS=true`, forms are submitted with sample data to find pages reachable only by acting. With an LLM configured, the explorer also records up to `JOURNEYS_PER_EXPLORATION` multi-step journeys (see `app/explorer/journeys.py`): the model drives the browser, every step is validated against the live page, and the run is saved as a deterministic test. The model may only flag text that is literally on the page as suspicious (`assert_text_absent`, soft).

**Bugs** — one per failed execution, keyed by a signature such as `http:<page>:404`, `js:<page>:<message without line numbers>`, `req:<url>:<status>`, `overflow:<page>:<width>`. Same signature → same bug (occurrences +1, evidence refreshed, severity can only rise).

## 10. User workflows

```
Create project ──► Explore (live log) ──► Review pages ──► Generate tests ──► Review/disable tests
      │                                                                              │
      └──────────────────────────────── Run tests (live) ◄───────────────────────────┘
                                             │
                           Bugs (triage, AI analysis) ──► Report (HTML/PDF)
```

## 11. System architecture

Modular monolith: Next.js frontend → FastAPI API → in-process job runner → browser layer (agent-browser CLI → Chrome) and LLM client (any OpenAI-compatible endpoint), persisting to PostgreSQL (Supabase) or SQLite. Details: [ARCHITECTURE.md](ARCHITECTURE.md).

## 12. Database design

Tables: `projects`, `explorations`, `discovered_pages`, `test_cases`, `test_runs`, `test_executions`, `bugs`. Element inventories, steps, step results and evidence references are JSON columns. Details and the mapping to the originally requested entities: [DATABASE.md](DATABASE.md).

## 13. API specifications

REST under `/api`, SSE for job progress, `/evidence/*` for screenshots, `/health`. Full list: [API.md](API.md).

## 14. Browser automation architecture

`BrowserSession` interface with capability detection; `AgentBrowserSession` adapter over the agent-browser CLI; engine selection by required capabilities. Details: [BROWSER_ENGINE.md](BROWSER_ENGINE.md).

## 15. AI integration architecture

- One client (`app/ai/llm.py`) for any OpenAI-compatible `/chat/completions` endpoint (Gemini, NVIDIA build.nvidia.com, OpenRouter, Ollama). Configured by `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`; absent → AI features report "not configured" and everything else works.
- **Planner** (`app/planner/ai.py`): structured JSON → `PlannedTest` Pydantic schema → policy validation.
- **Failure analysis** (`app/ai/analysis.py`): evidence only; output fields `summary`, `failure_type`, `confirmed_facts`, `hypotheses`, `suggested_fixes`, `confidence`, `evidence_used`. Runs automatically for new bugs after a run (max 20) and on demand.
- The LLM never decides pass/fail.

## 16. Security requirements

| Threat | Control (implemented) |
|---|---|
| SSRF to internal services | `check_url`: http/https only, no URL credentials, DNS resolved, every resolved IP must be global; loopback/private allowed only with `ALLOW_PRIVATE_TARGETS=true`; link-local (169.254.169.254), multicast, reserved, unspecified and metadata hostnames always blocked. |
| DNS rebinding | The validated IP is pinned in Chrome with `--host-resolver-rules=MAP host ip`. |
| Redirect / in-page navigation to internal hosts | After every navigating step the current URL is re-checked; blocked destinations abort the test (`error`) and the tab goes to `about:blank`. Off-site redirects during exploration are not inventoried. |
| Command injection | Subprocess with argument lists, no shell; page/AI-controlled values placed after `--`. |
| Prompt injection | Site content fenced as untrusted data (fence cannot be closed by page text); system prompt says to ignore instructions in it; outputs validated against the action allowlist and inventory selectors. |
| Destructive actions | Destructive-looking links/buttons skipped; real-data form submissions disabled by default; AI told not to plan them; `press` restricted to safe keys. |
| Authorization | Project creation requires an explicit "I am authorized" confirmation. |
| Account access | Email one-time-code sign-in (Better Auth); session cookie is httpOnly; every API call is scoped to the signed-in user and other people's ids return 404; evidence files are owner-only. |
| Secrets | Only in `backend/.env` (git-ignored); the Settings page never shows the API key. |
| Runaway resources | Per-command timeout (45 s), per-job timeout (900 s), concurrency limit (2), crawl limits, browser idle timeout (15 min). |

Known gaps: third-party subresources are not pinned (see [BROWSER_ENGINE.md](BROWSER_ENGINE.md)).

## 17. Error-handling strategy

- Browser failures raise `BrowserError` → test step `error`, never a bug.
- Assertion failures → `failed` → bug.
- Job boundary catches everything, stores the reason on the job row (`error`) and in its log.
- LLM failures (`LLMError`) are returned to the user (`ai_error`) and logged; never fatal to a run.
- API: 404 unknown ids, 409 conflicting state (job already running, nothing to run, explore first), 422 validation/unsafe URL, 503 AI or PDF unavailable.

## 18. Testing strategy

- **Unit** (`tests/test_unit.py`): URL guard, normalization, crawler link policy, step schema allowlist, AI test validation, prompt fence, JSON extraction, URL matching, failed-request filtering, bug fingerprint de-duplication, sample values, page classification, engine selection, AI planner against a mocked endpoint.
- **End-to-end** (`tests/test_e2e.py`): real agent-browser + Chrome against `tests/fixture_site` (planted 404 link, JS error, 500 API, mobile overflow, `novalidate` form) through the HTTP API: create → explore → generate → run → bugs → de-dup on re-run → HTML/PDF report → dashboard; cancellation; SSRF rejection; no leaked browser sessions.
- Tests run on uvloop like production. `make test` runs backend lint + tests and frontend lint + typecheck.

## 19. Deployment strategy

- Local: `make run_backend` (migrates, starts API on `PORT`), `make run_frontend`.
- Database: set `DATABASE_URL` to the Supabase Postgres URI (pooler supported; prepared statements disabled), run `alembic upgrade head`.
- Single API process (in-process jobs). Host needs Chrome (or `agent-browser install`) and Node 22+ for the agent-browser CLI.
- Frontend: any Next.js host; set `NEXT_PUBLIC_API_URL` and the API's `CORS_ORIGINS`.
- Evidence: local `STORAGE_DIR`; use object storage before running more than one API host.

## 20. MVP acceptance criteria

| # | Criterion | Status |
|---|---|---|
| 1 | Open the dashboard | ✅ |
| 2 | Create a project | ✅ |
| 3 | Submit an authorized URL | ✅ (authorization checkbox + SSRF guard) |
| 4 | Launch an actual browser session | ✅ agent-browser + Chrome |
| 5 | Explore automatically | ✅ |
| 6 | Discover pages and interactive elements | ✅ |
| 7 | Generate meaningful test cases | ✅ rules; AI path implemented, not yet run against a live provider |
| 8 | Execute tests through a browser | ✅ |
| 9 | Verify actual outcomes | ✅ deterministic assertions |
| 10 | Detect application failures | ✅ all 6 planted fixture defects found |
| 11 | Capture screenshots and logs | ✅ |
| 12 | View bugs and reproduction steps | ✅ |
| 13 | Receive AI explanations | ⚠️ implemented; needs an LLM key to verify live |
| 14 | Monitor execution progress | ✅ SSE |
| 15 | Generate and download a report | ✅ HTML + PDF |

## 21. Future roadmap

See [DEVELOPMENT_ROADMAP.md](DEVELOPMENT_ROADMAP.md): authentication and multi-user, external link checks, authenticated-site testing, a worker queue, object storage, Lightpanda/Firefox verification, scheduled runs, CI integration.
