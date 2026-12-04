# Post-M2 architecture: audit and plan

Audit of the repository on 2026-12-04, before the product-expansion work (vault, test management, defects, Excel, analytics, PDF, Playwright, CI). The older [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md) describes the pre-M1 system; this file states what exists **now** and, separately, what is **proposed**. Status of each item: [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

## 1. What exists

```
Next.js 16 (session, UI) --signed header--> FastAPI --> Postgres/SQLite
CI (ci/testpilot.py)     --API token------>    |
                                               +-- in-process jobs (explore, run)
                                                     +-- sandbox (Linux namespaces)
                                                     |     agent-browser + Chrome --> filtering proxy --> site under test
                                                     +-- evidence files on local disk
```

| Area | Where | What it does |
|---|---|---|
| API routes | `backend/app/api/` (`projects`, `runs`, `bugs`, `tokens`, `meta`, `deps`) | CRUD, jobs, SSE, reports, tokens. Ownership through `owned()` / `owned_project()`; foreign ids are 404 |
| Auth | `app/auth.py`, `app/tokens.py`, `app/scopes.py`; `frontend/lib/auth.ts`, `frontend/app/api/tp/` | Better Auth sessions; HMAC gateway header; API tokens with a fail-closed per-route scope table |
| Data | `app/models.py`, `backend/migrations/versions/` | `projects`, `explorations`, `discovered_pages`, `test_cases`, `test_runs`, `test_executions`, `bugs`, `api_tokens` |
| Discovery and planning | `app/explorer/`, `app/planner/`, `app/ai/` | Bounded crawl, rule and AI test generation, recorded journeys, step allowlist |
| Execution | `app/executor/`, `app/jobs.py` | Isolated tests, re-run and flake classification, run verdict |
| Browser | `app/browser/` | `BrowserSession` interface, `agent-browser` adapter |
| Security | `app/security/` | URL guard, address policy, per-session proxy, OS sandbox (new) |
| Findings | `app/bugs/detector.py` | Classification, confidence, root-cause de-duplication, questions |
| Reports | `app/reports/` | HTML, PDF (printed by the same browser), JSON contract 1.0, JUnit XML |
| UI | `frontend/app/(app)/`, `frontend/components/` | Dashboard, projects (overview, tests, pages, runs), run, bugs, reports, settings, API tokens. Shared primitives in `components/ui.tsx`, data in `lib/store.ts` and `lib/paged.ts` |
| CI | `ci/testpilot.py`, `.github/` | CLI with promised exit codes, composite action, repository CI, dependency audit, action end-to-end workflow |

### Existing data model against the requested one

| Requested | Today | Gap |
|---|---|---|
| Test case | `test_cases`: key, title, description, category (8), priority, preconditions, start URL, steps (JSON), expected result, source `rule`/`ai`, enabled, last status | No module/submodule/feature, objective, test data, role, environment, severity, type taxonomy, automation status, owner, tags, requirement refs, manual cases, history, attachments |
| Suite | none (`test_runs.test_case_ids` is an ad-hoc selection) | whole entity |
| Execution attempt | `test_executions` per test per run; `attempts` JSON for re-runs; step results, console, network, one screenshot | No environment, browser version, source type, expected/actual split, trace, video; statuses lack `timed_out`, `cancelled`, `incomplete` per test |
| Defect | `bugs`: severity, status (`open`, `resolved`, `ignored`, `needs_review`), classification, confidence, repro steps, logs, screenshot, occurrences, first/last seen, AI analysis | No priority, owner, lifecycle, history, retest record, links to many cases/attempts, duplicate marking, root cause field |
| Credential, auth profile, role, environment | none. Fill values in `test_cases.steps` are plaintext | whole area |
| Report snapshot, audit event | audit is log lines (`app/audit.py`) | persistent tables |
| Playwright project/script | none | whole area |

### Reference workbook

`Orbits_Functional_Testing.xlsx` (outside this repository; read, not copied) has: a dashboard with one chart and summary formulas; a test case library (ID, module, feature, scenario, objective, preconditions, test data, manual steps, expected result, priority, type, role, environment, active, automation candidate, owner, last reviewed, notes); an execution log that looks up case fields by ID and flags missing entries; a defect register; a printable test script driven by a chosen case ID; a lists sheet that feeds the dropdowns; and a guide for manual testers. The product workbook (phase E) keeps that organisation and adds the module, type, environment, trend and legend sheets.

## 2. What changed in this phase (A)

* **OS isolation (T2b)** for the browser: `app/security/sandbox.py` + `sandbox_agent.py`. See [SECURE_BROWSER_NETWORKING.md](SECURE_BROWSER_NETWORKING.md) layer 4.
* Runs record `os_isolated` (migration `e6a8c0d2f4b5`); Settings, the run page and the HTML/JSON reports show it.
* The browser inherits an allowlisted environment, sandboxed or not.
* CI: dependency audit, a `ci-verify/**` trigger, `action-e2e.yml`, and an `artifact-name` input on the action.

## 3. Proposed: feature-to-file map for the remaining phases

Nothing in this section exists yet. Reuse comes first; a new table appears only where no existing one can carry the fact.

| Phase | Extend | Add | New dependency |
|---|---|---|---|
| **B Vault** | `models.py`, `scopes.py` (new routes are session-only by default), `api/deps.py` ownership, `executor/runner.py` (resolve `{{secret:…}}` at the last moment), `audit.py` (also persist), `bugs/detector.py` and `reports/` (redaction), `components/ui.tsx` | `app/vault/` (cipher, resolver, redactor), `api/vault.py`; tables `environments`, `credentials`, `credential_versions`, `auth_profiles`, `audit_events`; `frontend/app/(app)/vault/` | `cryptography` (authenticated encryption) |
| **C Test management** | `test_cases` (new columns; existing rows stay valid), `planner/` (review queue, duplicate check), `components/views/TestCases.tsx` | tables `modules` (self-referencing: module, submodule, feature), `test_suites`, `test_suite_cases`, `test_case_versions`; routes and views | none |
| **D Execution and defects** | `test_executions` (environment, browser version, source, expected/actual), `bugs` (priority, owner, lifecycle, root cause), `executor/runner.py` (trace, console, network capture) | tables `execution_artifacts`, `defect_links`, `defect_history`; defect register UI | none (agent-browser already records traces and video) |
| **E Excel** | `api/runs.py` pattern for downloads | `app/metrics/` (**the one place metrics are computed**, used by E, F and the dashboard), `app/reports/workbook.py` | `XlsxWriter` (native charts, validation); `openpyxl` as a test-only reader |
| **F Analytics and PDF** | `app/metrics/`, `app/reports/service.py` and `report.html.j2` (PDF stays browser-printed) | `api/analytics.py`, analytics views with SVG charts, report snapshot table | decide on a chart library only if hand-written SVG is not enough |
| **G Playwright** | `security/sandbox.py` (run Node inside the same boundary), `test_executions.source`, `app/metrics/` | `app/playwright/` (generate, parse, run), script and version tables, Code Studio UI | `@playwright/test` in a separate worker directory; **needs a disk-budget check first** (about 12 GB free) |
| **H CI/CD** | `ci/testpilot.py` (preview URL override, suite selection), `jobs.py` | schedules table and runner, notification hooks | none |

### Constraints that carry forward

* One API process, jobs in memory. Schedules (H) and Playwright workers (G) push towards a database-backed queue; that decision belongs to G.
* Local disk is the artifact store. Video and traces (D) need a retention limit before they are switched on by default.
* The development database is hosted (Supabase). Migrations are tested on throwaway SQLite and **applied by the owner**, never by this work.
