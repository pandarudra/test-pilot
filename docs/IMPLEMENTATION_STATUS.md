# Implementation status

As of 2026-12-01. "Verified" means covered by an automated test, or checked by driving the real UI in a browser. Nothing is marked complete on the strength of reading the code alone.

Legend: ✅ Completed · 🟡 Partially completed · ❌ Not implemented · ⛔ Blocked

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
| Re-validation after in-test navigation | ✅ | implemented in `guard_location`; ⚠️ no test exercises a malicious redirect yet |
| Subresource egress control | ❌ | needs a filtering proxy (roadmap) |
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

## What you need to do

1. Put your LLM settings in `backend/.env` (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`); examples are in `.env.example`. Then use "Add AI-planned tests" on a project.
2. Put your Supabase URI in `DATABASE_URL`, then run `make migrate`.
3. To try the bundled buggy site: `make fixture_site`, set `ALLOW_PRIVATE_TARGETS=true`, restart the API, and create a project for `http://127.0.0.1:8765/`.
