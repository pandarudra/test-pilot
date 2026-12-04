# QA coverage and traceability matrix

Status as of 2026-12-03. Written before milestone M1; rows touched by M1 are marked **M1** and were updated after it was verified. Standards are **reference frameworks, not claims of certification or compliance**. A row is only "Implemented and verified" if an automated test or the benchmark exercises it; the test column names the file (names of individual tests are in `backend/tests/`).

Status key: **V** implemented and verified · **U** implemented, unverified · **P** partial · **M** missing · **B** blocked by architecture · **X** needs an external integration.

References: ISO/IEC/IEEE 29119 (test terminology, process), ISO/IEC 25010 (quality model: functional suitability, performance efficiency, compatibility, usability/accessibility, reliability, security), WCAG 2.2, WAI-ARIA APG, axe-core, Core Web Vitals, Lighthouse, OWASP Top 10, OWASP ASVS, JUnit XML.

## 1. Testing domains (brief §4)

| § | Domain | Standard / ISO 25010 | Implemented capability | Status | Automated test / evidence | Known limitation |
|---|---|---|---|---|---|---|
| 4.1 | Functional | 25010 functional suitability | Link tests, button effect oracle, form tests (empty, invalid email, maxlength, valid), page health | P | e2e, benchmark | No CRUD, search, filter, sort, pagination, upload/download, modal, tab, menu, accordion, dropdown or empty/loading-state tests. Business outcome is checked only through "something observable changed". |
| 4.2 | Behavioral | 25010 functional correctness | Broken-text scan, success-message oracle, no-effect → question | P | benchmark D02 D04 D09 D10 | No user-supplied business rules; no calculation checks except AI-flagged anomalies (D06, question only). |
| 4.3 | Stateful journeys | 29119 test design | AI-recorded journeys (≤6 steps, ≤3 per exploration), replayed deterministically | P | `test_unit.py` (journey/step validation), benchmark `ai` | No preconditions, branching, cleanup, shared fixtures; no `select`/`check`; no auth; storage cleared but cookies are not (F1). |
| 4.4 | Accessibility | WCAG 2.2 A/AA, WAI-ARIA, axe-core | axe audit per page; serious/critical fail | P | e2e, benchmark D03 D05 D12 | No keyboard, focus order/visibility, dialog focus, heading or form-error checks; no WCAG-tag mapping; no "needs manual AT review" list; AAA not attempted. |
| 4.5 | Visual regression | n/a | Screenshots are stored as evidence only | M | none | No baselines, diffing, masks, review UI. |
| 4.6 | Responsive | 25010 usability | Horizontal-overflow check at 375 and 768 px on first 8 pages | P | e2e, benchmark D11 | Two viewports; no clipped text, overlap, touch target, hidden control or layout-shift checks; no custom viewports. |
| 4.7 | Cross-browser | 25010 compatibility | Adapter declares Firefox; Chrome only is used | B (WebKit) / U (Firefox) | `test_engine_selection_is_capability_based` | Firefox not installed or verified; WebKit impossible with agent-browser. See [CURRENT_ARCHITECTURE.md §5](CURRENT_ARCHITECTURE.md). |
| 4.8 | Performance | Core Web Vitals, Lighthouse | None (category enum exists, no test emits it) | M | none | agent-browser `vitals`/`trace` available but unwired. |
| 4.9 | API / network | 25010 reliability | Failed same-site requests (4xx/5xx/transport), console errors, HTTP status of documents | P | e2e, benchmark D13 | Same-site only; no content-type, redirect, latency, CORS-specific, or user-defined API assertions; no JSON-schema checks. |
| 4.10 | Security-oriented | OWASP Top 10, ASVS | None against the *target*. **M2** hardens TestPilot itself: SSRF egress proxy, API tokens, audit events | M (target testing) / V (self-protection) | `test_egress*.py`, `test_tokens.py` | Passive header/cookie/mixed-content checks are planned (M4). |
| 4.11 | Reliability / resilience | 25010 reliability | **M1:** failed tests re-run from a clean state, classified reproducible / intermittent / inconclusive / infrastructure, flaky tests reported separately. Resilience *scenarios* (offline, slow or failing responses, duplicate submission) are still absent | P | `test_reliability.py` (13 unit cases, 3 real-browser) | No fault-injection tests yet; agent-browser `network route`/`set offline` are available but unwired (M4). |
| 4.12 | Forms / input | 29119 | Empty, malformed email, maxlength, valid submit (opt-in) | P | e2e, benchmark D08 D10 | No boundary/unicode/special-character, cross-field, dependent-field or duplicate-submission tests. |

## 2. Platform capabilities (brief §§5–12)

| § | Capability | Status | Evidence | Gap |
|---|---|---|---|---|
| 3A | Discovery: crawl, links, forms, buttons, nav, SPA routes, app map | P | e2e, benchmark | No sitemap, no client-side route capture, no modal/tab/accordion discovery, no stable element ids or reachability graph, no role-aware crawl. |
| 3B | AI: validated structured plans, provider-independent, retries, deterministic fallback | V (core) / P | `test_unit.py` (planner, client, 429) | No token budget, no capability probing beyond `/models`, no response cache, no cost estimate. |
| 3C | Execution engine | P | e2e, `test_reliability.py` | Sequential single session. Isolation (F1) and retry (F2) fixed in M1. No trace/video, no multi-tab. |
| 3D | Verification: modular assertions with expected/actual/status/evidence/duration/classification | P | e2e | Assertions return `(passed, detail)` only: no expected/actual split, no per-assertion duration or classification. |
| 3E | Reporting: dedup, severity, repro steps, evidence, HTML/PDF, **M2: JSON (versioned) and JUnit XML** | V (exports) / P | e2e, benchmark, `test_reliability.py`, `test_export.py` (30: JSON Schema, Jenkins + Surefire XSD, escaping, Unicode, 5 000 tests, empty/partial runs, determinism, endpoints) | Still no historical comparison, trace/video; the HTML/PDF report has no tests of its own beyond e2e. |
| 5 | Auth vault, roles, session restore | M | none | F6. |
| 6 | Agent loop with budgets | P | benchmark `ai` | Step and time budgets exist; no token/retry budgets, no human-approval gate for destructive actions (they are refused outright). |
| 7 | Test management (suites, versions, approval, manual cases, history) | M | `enabled` flag only | |
| 8 | Run lifecycle: states, isolation, cancellation, resumable reports | P | e2e (cancel), `test_reliability.py` | M1: `timed_out` status, derived verdict, isolation. Timeout path untested; not resumable (F5); queued/running/cancelled as before. |
| 9 | Bug report completeness | P | e2e | Missing confidence, classification, browser/viewport/environment, video/trace, related tests. |
| 10 | SaaS UI (dashboard, projects, explorer, studio, live run, reports, settings) | P | Browser-driven walkthrough documented in IMPLEMENTATION_STATUS | Dashboard lacks trends/flaky/coverage; no app-map graph; Test Studio is a list with an enable toggle (no editing/approval); settings are read-only. |
| 11 | CI/CD: API tokens, JUnit/JSON, exit codes, GitHub Action (**M2**); webhooks, schedules (M8) | V (tokens, exports, CLI) / U (GitHub workflow) / M (webhooks, schedules) | `test_tokens.py` (27), `test_export.py` (30), `test_ci_cli.py` (20: every exit code against a real server + Chrome; no token in output); UI verified in a real browser | The composite action and workflows have not been run on GitHub's runners. No webhooks or schedules. Tokens are per user (no organisations yet). |
| 12 | SaaS security: tenant isolation, RBAC, rate limits, audit log, SSRF, secrets | P | `test_auth.py`, `test_tokens.py` (isolation V, token scopes V); **M2:** `test_egress.py` (128) + `test_egress_browser.py` (10, real Chrome) for SSRF; throttling tests | SSRF closed for the browser process; **2026-12-04:** OS isolation of the browser (`test_sandbox.py`), verified on the development machine only; no RBAC beyond owner and token scopes; rate limits are per process; audit events are logs, not a table; no vault (M3). |
| 14 | Benchmark framework | P | `tests/bench` | One site, regex scoring co-written with the engine (F8); no repeats, precision, flake rate, cost, CI gate. |
| 15 | Scale and cost | P | semaphore, caps | No queue priorities, quotas, metering, cost estimates, retention. |

## 3. Release gates (brief §14) and where they stand

| Gate | Today |
|---|---|
| 100 % of planted defects found in supported categories | 14/14 on one self-authored site (regression guard, not recall). |
| Zero false confirmed defects on clean controls | 0 on one control page. Needs more controls. |
| Uncertain findings classified separately | Yes for no-effect and AI guesses (`needs_review`). Not yet for flaky/infrastructure. |
| Critical findings carry reproducible evidence | **After M1:** a finding is `confirmed` only if it reproduced on every re-run; screenshot, repro steps and per-attempt record are kept. Holds for assertion failures; not yet extended to the passive engines of M4. |
| Existing tests keep passing | 59 pass. |
| No tenant-isolation violations | `test_auth.py` covers read isolation; `test_tokens.py` adds token isolation (user A's and project-bound tokens cannot see B; exports and evidence included). Write paths follow the same `owned()` helper. |
| No leaked secrets | API tokens are hash-only and never logged (tests grep the logs; the CLI redacts them). No target-site credentials are handled yet; **will not hold** once they exist unless M3 ships redaction first. |
| No silent execution failures | After M1: errors recorded per step and per attempt; timeout is `timed_out`; infrastructure errors never create bugs. |
| No unresolved critical security vulnerability | **F3 closed for the browser process (M2, verified in a real browser).** **T2b:** implemented 2026-12-04 and verified on the development machine; **still blocks a multi-tenant release** until verified on the deployment. |

## 4. Updating this matrix

A row moves to **V** only when a named automated test (or a benchmark case with ground truth that was not tuned to it) fails if the capability breaks. Each milestone in [TECHNICAL_ROADMAP.md](TECHNICAL_ROADMAP.md) lists the rows it changes.
