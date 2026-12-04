# Implementation status

As of 2026-12-01. "Verified" means covered by an automated test, or checked by driving the real UI in a browser. Nothing is marked complete on the strength of reading the code alone.

Legend: ✅ Completed · 🟡 Partially completed · ❌ Not implemented · ⛔ Blocked

## Added 2026-12-04: saved logins, full-site crawl, test sheet, analytics, Playwright export

Details, limits and evidence: [LOGIN_AND_EXPORTS.md](LOGIN_AND_EXPORTS.md). ✅ saved login and signed-in testing (one role per project) · ✅ site map tree · 🟡 Excel workbook (not opened in Excel/LibreOffice yet) · 🟡 analytics (no filters, drill-down or release policy) · 🟡 Playwright (export only; no import or running of developer scripts).

## How it was verified

- `make test` → backend `ruff` clean, **48 pytest tests pass** (27 unit, 9 auth, 8 pagination/performance, 4 end-to-end with real agent-browser + Chrome, on uvloop), frontend `eslint` + `tsc` clean.
- `next build` succeeds (all dynamic routes are Partial Prerender).
- Manual UI walkthrough driven with agent-browser against the fixture site: create project → live exploration → generate (36 tests) → live run (34 tests, 26 passed / 8 failed / 0 errors) → 7 distinct bugs → bug detail → HTML and PDF report → 390 px mobile check (no horizontal overflow).

## Features

| Feature | Status | Evidence / notes |
|---|---|---|
| Project CRUD with authorization confirmation | ✅ | e2e: 422 without `authorized`, create, get, list, delete path |
| SSRF guard (schemes, credentials, private/link-local/metadata, DNS) | ✅ | unit tests; e2e rejects `127.0.0.1` when not allowed |
| DNS pinning for target host | ✅ | adapter passes `--host-resolver-rules`; probed manually; used in every e2e session |
| Re-validation after in-test navigation | ✅ | `guard_location`; since M2 every redirect hop is also judged by the egress proxy, with tests |
| Subresource egress control | ✅ (browser process) | M2 filtering proxy, verified with a hostile page in real Chrome; OS/container isolation still missing, see the M2 section |
| Bounded crawler (limits, normalization, de-dup, skip files/destructive links) | ✅ | unit + e2e (duplicate `/index.html` skipped) |
| Page inventory (title, type, status, headings, links, forms, fields, buttons, inputs, menus) | ✅ | e2e checks contact form fields, 404 status |
| Accessibility tree + axe audit | ✅ | e2e checks tree; a11y tests run |
| Exploration screenshots | ✅ | e2e checks `screenshot_url` |
| Rule-based test generation (9 kinds) | ✅ | e2e checks categories and that real-data submissions start disabled |
| AI test planning with validation | 🟡 | validation and request format tested against a mocked endpoint; **not run against a live Gemini/NVIDIA model** (no key configured) |
| Test step allowlist | ✅ | unit tests reject unknown actions/fields/keys |
| Execution engine + 10 assertion types | ✅ | e2e run; each planted defect fails the right assertion |
| failed / error / skipped distinction | ✅ | e2e: 0 automation errors on fixture; skipped path covered by capability check (no dedicated test) |
| Console, uncaught error, network, HTTP status capture | ✅ | e2e bugs include JS error, 500 request, 404 page |
| Responsive tests (375/768 px) | ✅ | e2e finds overflow on `wide.html` |
| Bug classification + severity | ✅ | e2e categories: navigation, functional, network, ui, validation |
| Bug de-duplication + reopen on regression | 🟡 | de-dup verified (re-run increments `occurrences`, one 404 → one bug); reopen-on-resolved implemented, not tested |
| Reproduction steps + evidence per bug | ✅ | e2e asserts steps and screenshot on every bug |
| AI failure analysis | 🟡 | implemented, auto-runs on new bugs when configured, on-demand endpoint; **not verified live** |
| Background jobs, progress, logs | ✅ | e2e + UI |
| Cancellation | ✅ | e2e cancels a run mid-way |
| Job timeout / restart recovery | 🟡 | implemented (`JOB_TIMEOUT_SECONDS`, `mark_interrupted`); not tested |
| Concurrency limit | 🟡 | semaphore implemented; not load-tested |
| Live updates (SSE) | ✅ | e2e reads stream to `event: done`; UI live run page |
| Browser sessions always closed | ✅ | e2e asserts no `tp-` sessions remain |
| HTML report (self-contained) | ✅ | e2e checks content + inlined screenshot |
| PDF report | ✅ | e2e checks `%PDF` |
| Dashboard stats | ✅ | e2e + UI |
| Frontend: 15 routes, loading/empty/error states, search/filter/pagination | ✅ | build + UI walkthrough (bugs pagination not exercised beyond one page) |
| Settings page (read-only) | ✅ | UI |
| Zustand state (query cache, live jobs, UI) | ✅ | production build + UI walkthrough |
| Optimistic updates with rollback | ✅ | verified in a browser: bug resolve updates list and sidebar count before the (delayed) request lands; a blocked test-case toggle flips instantly, rolls back and shows a toast |
| Sidebar layout (desktop rail, mobile overlay) | ✅ | screenshots at 1440px and 390px; no horizontal overflow |
| Redesign from the dark/light reference pair, with a light/dark/system theme | ✅ | production build; screenshots of app and landing in both themes |
| App screens redesigned after the landing page (horizon panels, windows, stages, open tables, inset sidebar) | ✅ | screenshots of dashboard, projects, new project, project overview, tests, pages, run, bug and settings in dark; dashboard, run and mobile overview in light; no horizontal overflow at 390px |
| Landing page at `/` (app moved to `/dashboard`) | ✅ | screenshots at 1440px and 390px in both themes; feature tabs, theme toggle and marquee exercised; no horizontal overflow |
| Alembic migrations | ✅ | `alembic check`: models match |
| Supabase/Postgres | 🟡 | migration applied to Supabase, `alembic check` clean, API boots and serves; full e2e flow not yet run on Postgres |
| Lightpanda / Obscura / Firefox engines | ⛔ | not installed (≈2.6 GB free disk); declared as unverified |
| Cloud browser providers | ❌ | supported by agent-browser; not wired (no paid infra for MVP) |
| External link checking | ❌ | roadmap |
| Email one-time-code sign-in, protected routes, per-user data | ✅ | real-browser run: redirect to login, wrong code rejected, emailed code accepted, dashboard behind it, second user sees nothing of the first, sign-out re-protects; 8 API tests (signed header, 401s, isolation, evidence, orphan claim) |
| Pagination on every list, server-side search and filters, paged run results | ✅ | 8 API tests (slices, totals, limits, filters, ownership) and a browser run on seeded data: projects 28, pages 40, test cases 36, runs 25, bugs 35, results 82; search and filter reset to page 1; selection scoped to the page |
| gzip, conditional GET/304 and immutable caching, light list queries, composite indexes, stored page counts | ✅ | tests for gzip rules (large JSON yes; small, stream, images no), wire size, 304s, and that the pages-list SQL never selects the heavy columns; 7.9 KB → 1.2 KB through the gateway; live progress verified still streaming (events 1 s apart, uncompressed) |
| Random UUID project ids in URLs and the API (migration backfills existing projects) | ✅ | 40 tests incl. integer ids 404 for owner and others; migration run on a database that already had a project; browser check of every project tab, optimistic toggle and bug counts |
| Email delivery of codes (Resend) | 🟡 | request format, placeholder fallback, production failure and Resend refusals tested against a local stand-in for its API; **not sent through the real Resend service** (add your key) |
| Page gate validates the session before render (no flash); stale cookies cleared; signed-in `/login` bounces | ✅ | HTTP and browser checks: 307 for no/garbage cookie, 200 for valid, ~5 ms vs ~2 ms; revoked cookie gets 401 from the gateway at once (page shell can survive ≤60 s, documented) |
| Auth on Supabase/Postgres | 🟡 | `AUTH_DATABASE_URL` supported; only the SQLite default was run |
| Celery + Redis workers | ❌ | replaced by in-process jobs on purpose (see ARCHITECTURE.md) |
| Object storage for evidence | ❌ | local disk; roadmap |
| Traces / video evidence | ❌ | roadmap |
| Deployment configuration | ❌ | documented only |

## Added 2026-12-02 (QA-efficiency work; see [EFFICIENCY_REPORT.md](EFFICIENCY_REPORT.md))

Measured on the held-out benchmark in `backend/tests/bench` (14 planted defects + a clean control page): recall went from 9/14 to 13/14 without AI and with 0 false alarms and 0 duplicate reports; see the report for the AI-journey result.

| Feature | Status | Evidence / notes |
|---|---|---|
| AI client: every transport failure becomes `LLMError`, one retry on timeout/5xx, retired-model hint, Settings shows whether the configured model is still served | ✅ | unit tests (timeout, 410); live: the old `.env` model really is retired |
| Broken-text check (`undefined`, `NaN`, `[object Object]`, `{{ }}`, placeholder) on every page and after every action | ✅ | benchmark D09 |
| Needs-review tier: a control with no observable effect is a question ("what should it do?") with a proposed behavior, never a bug; owner answers or marks "works as intended"; shown in UI, report and dashboard | ✅ | benchmark D02, D04; control page produces none; unit tests; UI type-checked, not exercised in a browser |
| Form outcome oracle: empty or invalid submit must not show "thank you / sent" | ✅ | benchmark D08, D10 |
| One root cause = one bug (overflow across viewports, form accepting input across tests) | ✅ | benchmark: 0 duplicates; unit test |
| Deeper discovery: safe button clicks, optional form submission (`EXPLORE_SUBMIT_FORMS`), error pages no longer merged | ✅ | benchmark finds `/account.html` behind the login form |
| AI-recorded journeys replayed as deterministic tests; AI may only flag text literally on the page, as a question | 🟡 | recorder works live (cart journey recorded with an anomaly); slow on free models, so time-boxed (`JOURNEY_BUDGET_SECONDS`) |
| Self-scoring benchmark (`tests/bench`) | ✅ | `drive.py rules\|ai`, `manifest.py` |
| Dropdowns/checkboxes in journeys, authenticated areas, SPA route detection | ❌ | not built |

## Added 2026-12-03 (M1 trustworthy execution; see [TECHNICAL_ROADMAP.md](TECHNICAL_ROADMAP.md))

Audit and plan: [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md), [PRODUCT_REQUIREMENTS.md](PRODUCT_REQUIREMENTS.md), [QA_COVERAGE_MATRIX.md](QA_COVERAGE_MATRIX.md), [SECURITY_THREAT_MODEL.md](SECURITY_THREAT_MODEL.md), [TESTING_STRATEGY.md](TESTING_STRATEGY.md). Suite: **75 tests pass**, `ruff`, `tsc`, `eslint` clean.

| Feature | Status | Evidence / notes |
|---|---|---|
| Test isolation: cookies and local/session storage cleared before every test and every attempt | ✅ | `test_one_tests_cookies_and_storage_do_not_leak_into_the_next` (failed before the change) |
| Failed or errored tests re-run from a clean state (`FLAKE_RETRIES`, default 2); reproducibility = reproducible / intermittent / inconclusive / infrastructure; every attempt recorded; the first failure's evidence is never overwritten | ✅ | unit table + 2 real-browser tests; benchmark: 0 flaky on the deterministic site |
| New execution status `flaky` (failed once, passed on re-run): counted separately, never a pass, never a confirmed defect | ✅ | integration test + UI |
| Bug `classification` (confirmed / suspected / flaky / needs clarification / works as intended) and deterministic `confidence`; only a reproduced failure is `confirmed`; re-detection can only raise it | ✅ | unit tests + UI; "not reproducible" is not built (needs history, M8) |
| Run `verdict` (passed / failed / partially failed / infrastructure error / timed out / cancelled) and job status `timed_out` | 🟡 | verdict logic unit-tested and shown in the UI; the `timed_out` job path (`jobs.py`) is not exercised by a test |
| Migration `c4e6a8b0d2f3` | 🟡 | tested on a throwaway SQLite database with old rows; **not applied to Supabase yet** |
| UI: verdict badge, Flaky stat/filter, attempt history, classification and confidence badges | ✅ | driven in a real browser; 390/768/1024 px without overflow |
| Run page refetches results when the run ends (pre-existing race dropped the last result) | ✅ | real-browser: list count equals header count at completion |

Known cost: runs with many failures take longer (benchmark 73 s vs about 50 s). Passing tests are not re-run.

## Added 2026-12-03 (M2 secure execution and CI/CD; see [TECHNICAL_ROADMAP.md](TECHNICAL_ROADMAP.md))

Suite: **290 tests pass** (M1 + M2), `ruff`, `tsc`, `eslint` clean. Design docs: [SECURE_BROWSER_NETWORKING.md](SECURE_BROWSER_NETWORKING.md), [API_TOKENS.md](API_TOKENS.md), [CI_INTEGRATION.md](CI_INTEGRATION.md), [api/REPORT_SCHEMA.md](api/REPORT_SCHEMA.md).

| Feature | Status | Evidence / notes |
|---|---|---|
| Address policy judged on the connected IP (v4/v6, mapped, NAT64, metadata, shared, reserved; private only with `ALLOW_PRIVATE_TARGETS`) | ✅ | `test_egress.py` (128 cases, mocked DNS, real `getaddrinfo` for encodings) |
| Per-session filtering egress proxy (CONNECT + http; resolve once, connect to the checked IP; redirects re-judged; WebSocket gate; connection/time/byte limits; denials audited) | ✅ | unit tests plus 10 real-Chrome tests against a hostile page: zero connections reach the forbidden listener; mutation-checked |
| Chrome cannot bypass the proxy (flags; no QUIC/WebRTC/DoH; proxy env stripped; fails closed; survives restart, popups, downloads, workers) | ✅ | `test_egress_browser.py` |
| Cancelled or failed browser launch cleans up the daemon and proxy (bug found while verifying M2) | ✅ | `test_a_launch_that_is_cancelled_or_fails_…`; fails without the fix |
| **OS/container egress isolation** | ❌ | documented with firewall guidance, not built or verifiable here. **Multi-tenant release blocked** |
| API tokens: create, list, revoke, rotate (grace), scopes (9), project binding, expiry, last used, throttling, hash-only, never logged | ✅ | `test_tokens.py` (27) |
| Token management UI (Settings → API tokens) | ✅ | driven in a real browser: create, one-time secret + copy, table, rotate, keep/confirm revoke, revoked state; 390/768/1024/1280 px without page overflow |
| JSON report (schema 1.0, JSON Schema, deterministic) and JUnit XML (Jenkins + Surefire XSD) | ✅ | `test_export.py` (30); examples in `docs/api/examples` |
| CI script `ci/testpilot.py`: exit codes 0/1/2/3/4/5/64, policies, no token leakage | ✅ | `test_ci_cli.py` (20): real server + real Chrome; also run through the Next.js gateway with a UI-created token |
| GitHub composite action, example workflow, repository CI workflow | 🟡 | YAML parsed; the CLI they call is tested; **not executed on GitHub's runners** |
| Structured audit events (egress, tokens, exports) | ✅ | tests grep for secrets; stored as log lines, **no audit table yet** (M10) |
| Organisation-scoped tokens | ❌ | no organisation entity; "all my projects" tokens exist |
| Migration `d5f7b9c1e3a4` (`api_tokens`) | 🟡 | upgrade, `alembic check`, downgrade and re-upgrade tested on SQLite (also in the CI workflow); **not applied to Supabase** |

Found and fixed while verifying: the audit redactor masked the numeric `token_id`; `async with` browser sessions leaked the daemon when cancelled during launch; the test fixture reused a connection pool across event loops.

## Added 2026-12-04 (phase A: M2 closure; see [POST_M2_ARCHITECTURE.md](POST_M2_ARCHITECTURE.md))

Suite: **314 tests passed in two consecutive full runs** (about 11 minutes each), `ruff`, `tsc`, `eslint` clean. Then a sandbox teardown fix was added: `test_sandbox.py` 25 passed (11.5 s, was 201 s); **the full suite has not been re-run since**. Benchmark `rules` before that fix: 13/14 (D06 missed), 0 duplicates, 0 unmatched.

| Feature | Status | Evidence / notes |
|---|---|---|
| OS isolation of the browser (T2b): own network, mount, PID and user namespaces; only way out is the filtering proxy; no host files, environment or writable host path | 🟡 | `test_sandbox.py` (24), real Chrome with proxy flags removed reaches nothing; **verified on the development machine only**, not on a deployment. Multi-tenant release stays blocked until it is |
| Resource limits per session: memory, tasks, CPU (cgroup), files and file size (rlimit), run time | 🟡 | tested here (`systemd --user`); a host without it isolates but cannot cap, and Settings says so |
| Fail closed; `BROWSER_SANDBOX=required/auto/off`; unisolated runs marked in job log, run page, HTML and JSON reports | ✅ | tests; run page and Settings checked in a real browser (390 px without overflow) |
| Migration `e6a8c0d2f4b5` (`test_runs.os_isolated`) | 🟡 | upgrade, `alembic check`, downgrade, re-upgrade on throwaway SQLite; **not applied to Supabase** (which was at `d5f7b9c1e3a4`, checked read-only on 2026-12-04) |
| Dependency audit in CI (`pip-audit`, `npm audit`) with policy | ✅ | run locally 2026-12-04: no known vulnerabilities |
| GitHub Actions: repository CI and the composite action end to end | 🟡 | workflows written; the end-to-end scenario dry-run locally gave all nine exit codes (0,1,2,3,3,3,3,4,5); **not yet run on GitHub's runners**; not committed |
| Persistent audit table, organisation tokens, shared rate limiter | ❌ | unchanged; audit table arrives with the vault (phase B) |

Found and fixed while verifying this phase:

* PDF reports returned 503 in the sandbox (the report was opened from host disk). Documents now cross as bytes.
* The sandbox shared writable host directories: a compromised browser could have planted a symlink for the host to follow into reports, or filled the host disk. Nothing host-visible is writable now.
* **Isolated browsers reported themselves offline** (loopback only), so sites with offline detection showed an offline screen: clicks failed and screenshots were wrong. Found on a real site from a failed AI-journey log; fixed with a dead-end `dummy` interface; reproduced before and verified after on that site. **Explorations and runs made with the earlier sandbox code can contain false failures: repeat them.**
* The action could not be called twice in one job (artifact name collision): new `artifact-name` input.
* Every sandbox teardown waited 10 s (`unshare` ignores SIGTERM), twice per session: exploring the benchmark took 28 s instead of 7 s. Now killed at once.

Known gap: if the API process is killed, its sandboxes live on until their 20-minute idle limit.

Not explained: two AI journeys in the same log failed with the driver's `os error 11` (no answer within 30 s). It did not reproduce; the full test suite was loading the same machine at that time, which is a likely but unproven cause.

## What you need to do

0. **Apply the new migration `e6a8c0d2f4b5`**: restart `make run_backend` or run `make migrate`. Until then a running API that reloaded this code errors on runs. Rollback: `cd backend && uv run alembic downgrade d5f7b9c1e3a4`.

1. Put your LLM settings in `backend/.env` (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`); examples are in `.env.example`. Then use "Add AI-planned tests" on a project.
2. Put your Supabase URI in `DATABASE_URL`, then run `make migrate`.
3. To try the bundled buggy site: `make fixture_site`, set `ALLOW_PRIVATE_TARGETS=true`, restart the API, and create a project for `http://127.0.0.1:8765/`.
