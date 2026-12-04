# Product requirements: TestPilot as an autonomous QA platform

Target-state requirements, written 2026-12-03. [PRD.md](PRD.md) is the MVP-era document and stays valid for what it already describes. Current state: [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md). Delivery order: [TECHNICAL_ROADMAP.md](TECHNICAL_ROADMAP.md). Standards are references, never claims of compliance.

## 1. Principles (non-negotiable)

1. **AI plans; deterministic engines execute and verify; evidence supports every finding.** The LLM never decides pass/fail and is never the sole authority for a defect.
2. **Uncertainty is a first-class output.** Findings carry a classification and a confidence; "I cannot tell" is an answer.
3. **A failure is never silently turned into a pass.** Re-runs add information; they do not erase the first failure.
4. **No AI, no problem.** Every capability that can be deterministic is; AI only adds coverage.
5. **Bounded and authorised.** Steps, time, tokens, domains and destructive actions are limited; the owner confirms they may test the target.
6. **Secrets never leave the vault** (logs, reports, screenshots, traces, prompts, API responses).

## 2. Users and jobs

| User | Job |
|---|---|
| Developer | Point TestPilot at a staging URL, get regression coverage without writing tests; gate a pull request. |
| QA lead | Review AI-generated tests, add business rules, triage findings, track quality over time. |
| Engineering manager | See release readiness: pass rate, trends, flaky tests, critical issues. |

## 3. Requirements

Priority: **P0** blocks a trustworthy release · **P1** core product · **P2** differentiator. "Test" names the acceptance check. Status is the matrix status today.

### 3.1 Discovery

| ID | Requirement | P | Milestone | Acceptance | Status |
|---|---|---|---|---|---|
| REQ-DIS-1 | Same-site BFS with page, depth, domain and destructive-action limits | P0 | done | e2e | V |
| REQ-DIS-2 | Stable element ids and an application map (pages, elements, forms, nav relationships, reachability) | P1 | M6 | map identical across two explorations of an unchanged site | M |
| REQ-DIS-3 | Sitemap, client-side route and modal/tab/accordion discovery | P1 | M6 | benchmark SPA app: all routes found | M |
| REQ-DIS-4 | Authenticated and role-aware exploration | P1 | M3 | admin-only page appears only for the admin profile | M |

### 3.2 Planning (AI Intelligence)

| ID | Requirement | P | Milestone | Acceptance | Status |
|---|---|---|---|---|---|
| REQ-AI-1 | Provider-independent client, retries, timeouts, model health, deterministic fallback | P0 | done | `test_unit.py` | V |
| REQ-AI-2 | Every AI plan validated against the live inventory before it can run | P0 | done | `test_ai_planner_accepts_valid_and_rejects_injected_tests` | V |
| REQ-AI-3 | Token and retry budgets per exploration; cost estimate; response caching where safe | P1 | M6/M8 | run aborts at budget, logs usage | M |
| REQ-AI-4 | Natural-language business rules → reviewable assertions | P2 | M6 | rule "total = sum of items" yields an approvable test | M |

### 3.3 Execution

| ID | Requirement | P | Milestone | Acceptance | Status |
|---|---|---|---|---|---|
| REQ-EX-1 | Tests isolated from each other (cookies, storage) | P0 | **M1** | cookie from test A invisible to test B | M |
| REQ-EX-2 | Failed tests re-run and classified reproducible / intermittent / inconclusive / infrastructure | P0 | **M1** | integration tests | M |
| REQ-EX-3 | Run states: queued, running, passed, failed, partially failed, cancelled, timed out, infrastructure error | P0 | **M1** | verdict unit test | P |
| REQ-EX-4 | Resource limits, graceful cancel, browser cleanup on crash | P0 | done / extend M10 | `test_no_browser_sessions_left_behind` | P |
| REQ-EX-5 | Network mock/offline, uploads, downloads, tabs, trace, video evidence | P1 | M4/M6 | per feature | M |
| REQ-EX-6 | Chromium, Firefox, WebKit | P1 | M9 | spike result | B |

### 3.4 Verification and reporting

| ID | Requirement | P | Milestone | Acceptance | Status |
|---|---|---|---|---|---|
| REQ-VER-1 | Click without observable change is a question, not a bug | P0 | done | benchmark D02 D04, control clean | V |
| REQ-VER-2 | Findings carry classification (confirmed, suspected, flaky, needs clarification, works as intended, not reproducible) and deterministic confidence | P0 | **M1** (not-reproducible: M8) | unit tests | M |
| REQ-VER-3 | Assertions report expected, actual, status, evidence, duration, failure class | P1 | M4 | schema + unit | M |
| REQ-VER-4 | Root-cause de-duplication | P0 | done | `test_one_root_cause_is_one_bug` | V |
| REQ-VER-5 | Each confirmed defect has reproduction steps, screenshot and, where enabled, trace/video | P0 | M1 (steps, screenshot) / M4 (trace) | e2e | P |
| REQ-VER-6 | JUnit XML and JSON export; infrastructure failures distinguishable from defects | P1 | M2 | schema validation | M |

### 3.5 Coverage domains
Accessibility (REQ-A11Y), visual (REQ-VIS), responsive (REQ-RWD), performance (REQ-PERF), API/network (REQ-NET), security-oriented passive checks (REQ-SEC), resilience (REQ-RES), forms (REQ-FORM). Each has its definition, standard reference and limits in [QA_COVERAGE_MATRIX.md](QA_COVERAGE_MATRIX.md); milestones M4 and M5 deliver them. Common acceptance: a planted defect in the benchmark is found, the clean control stays clean, and a test fails if the engine regresses.

Honesty constraints that are requirements, not footnotes:
- Accessibility reports list the checks that need manual assistive-technology evaluation.
- Performance findings are labelled lab measurements, never real-user metrics.
- Security checks are passive; verified and suspected findings are separate; no payloads.

### 3.6 Platform

| ID | Requirement | P | Milestone | Status |
|---|---|---|---|---|
| REQ-PLT-1 | Tenant isolation, project ownership | P0 | done | V (`test_auth.py`) |
| REQ-PLT-2 | No request from the test browser to private networks, metadata, or other blocked destinations, including redirects, subresources, rebinding | P0 | M2 | P (F3) |
| REQ-PLT-3 | API tokens, rate limits, audit log | P0 | M2 | M |
| REQ-PLT-4 | Encrypted secrets, redaction everywhere | P0 | M3 | M |
| REQ-PLT-5 | Environments, auth profiles, suites, test versions, approvals | P1 | M3 | M |
| REQ-PLT-6 | Schedules, regression selection, webhooks, GitHub/GitLab, policies | P1 | M8 | M |
| REQ-PLT-7 | Quotas, metering, retention | P1 | M8/M10 | M |
| REQ-PLT-8 | Dashboard from persisted data: pass/fail rate, trends, coverage, duration, critical issues, flaky tests | P1 | M1 (flaky) → M8 | P |

### 3.7 UI (no placeholder controls)
Every control does something; every list has loading, empty, error and partial states. Areas: dashboard, projects/environments, application explorer, test studio, live run, reports (executive summary, per-domain findings, evidence, history), settings. Verified by driving the UI in a real browser for every milestone that touches it.

## 3.8 Product expansion (brief of 2026-12-04)

Requested after M2. None of these is implemented unless [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) says so. Design: [POST_M2_ARCHITECTURE.md](POST_M2_ARCHITECTURE.md).

| ID | Requirement | Acceptance (a named test or real-browser check) | Phase |
|---|---|---|---|
| REQ-SEC-T2B | Browser cannot reach anything but the filtering proxy, at OS level, with resource limits; fails closed | `test_sandbox.py`; the same on each deployment | A |
| REQ-CI-1 | The GitHub action verified on GitHub's runners; dependency audit with a written policy | `action-e2e.yml` run; `audit` job | A |
| REQ-VLT-1 | Credentials (password, API key, bearer, OAuth tokens, custom headers) per environment and role; encrypted with a key kept outside the database; rotation, versions, revocation, expiry, access audit | unit, API, cross-project, canary-secret tests | B |
| REQ-VLT-2 | No secret in API responses, logs, step results, screenshots where avoidable, reports, exports, prompts or generated code | canary-secret grep over every output | B |
| REQ-VLT-3 | Authentication profiles with a required authenticated-state assertion; reusable state per role with no leakage between roles; re-login on expiry | real-browser tests on a fixture login | B |
| REQ-TM-1 | Module, submodule, feature; manual and automated cases with the full field set, test types, automation status, history | API and UI tests; existing cases migrate unchanged | C |
| REQ-TM-2 | Suites; AI generation with traceable source, duplicate check and review before entering the library | tests | C |
| REQ-EXD-1 | Immutable attempts with evidence; statuses passed, failed, flaky, needs review, skipped, infrastructure error, timed out, cancelled, incomplete | tests | D |
| REQ-EXD-2 | Defect register with lifecycle, history, retest, links to cases and attempts; infrastructure failures never become defects | tests | D |
| REQ-XLS-1 | Real `.xlsx`: ten sheets, formulas, charts from real data, validation, filters, formula-injection safe, scoped exports | workbook parsed in tests; opened in LibreOffice or Excel | E |
| REQ-ANA-1 | One metrics layer for UI, Excel and PDF; server-side aggregation; filters; drill-down; release assessment from explicit policies | aggregation tests; real-browser check | F |
| REQ-PDF-1 | Executive, execution, module, defect, regression, release and date-range reports from real data | tests; visual check | F |
| REQ-PW-1 | Generate Playwright TypeScript with environment-based configuration, no secrets, only supported assertions | generated code runs against the fixture site | G |
| REQ-PW-2 | Import and run developer scripts only in the isolated worker, with the same network policy; results in the shared execution model; versioned, never silently overwritten | hostile-script tests (SSRF, filesystem, resources) | G |
| REQ-CI-2 | PR gate, post-deploy verification, scheduled regression with per-project policies | end-to-end runs | H |

Update 2026-12-04: parts of REQ-XLS-1, REQ-ANA-1 and REQ-PW-1, and a single saved login per project (not the REQ-VLT vault), are built; see [LOGIN_AND_EXPORTS.md](LOGIN_AND_EXPORTS.md).

## 4. Release gates
As in the brief §14, tracked in [QA_COVERAGE_MATRIX.md §3](QA_COVERAGE_MATRIX.md). Recall figures are only quoted from held-out apps (M7); until then the 14/14 benchmark number is called what it is: a regression guard on a self-authored site.
