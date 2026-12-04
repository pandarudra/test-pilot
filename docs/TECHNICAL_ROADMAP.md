# Technical roadmap

Written 2026-12-03 from the audit in [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md). Order is by (1) trust and correctness, (2) security, (3) coverage impact, (4) dependency order. Each milestone is shippable on its own, keeps all existing tests green, and does not move a matrix row to **V** without a test (see [QA_COVERAGE_MATRIX.md](QA_COVERAGE_MATRIX.md)).

Constraints that shape the plan (from the project's environment): low local disk (≈11 GB free, 98 % used), hosted Postgres (Supabase), LLM through any OpenAI-compatible endpoint (Gemini or NVIDIA), no Docker/Redis. New services and dependencies are avoided unless a milestone names a reason.

## Current plan (2026-12-04): product expansion

The product-expansion brief replaces the numbering from M3 on. One phase at a time, each with tests, migrations, docs and a working UI. Design and file map: [POST_M2_ARCHITECTURE.md](POST_M2_ARCHITECTURE.md).

| Phase | Milestone | Content | Depends on | State |
|---|---|---|---|---|
| **A** | M2 closure | audit; OS isolation (T2b); GitHub verification; dependency audit; commit | M2 | see IMPLEMENTATION_STATUS |
| **B** | M3 | credential vault, authentication profiles, persistent audit log | A | not started |
| **C** | M4 | modules and features, test case management, suites, AI review queue | B (roles) | not started |
| **D** | M5 | immutable attempts, evidence, defect register | C | not started |
| **E** | M6 | Excel workbook and the shared metrics layer | D | not started |
| **F** | M7, M8 | analytics dashboard, PDF reports | E | not started |
| **G** | M9 | Playwright interoperability and Code Studio | A, D | not started |
| **H** | CI/CD | PR gate, post-deploy checks, scheduled regression | A, D | not started |

On 2026-12-04 the owner asked for login testing, Excel, analytics and Playwright export first: see [LOGIN_AND_EXPORTS.md](LOGIN_AND_EXPORTS.md) for what of B, E, F and G now exists. The rest of those phases is unchanged.

Backlog from the earlier plan, not in this brief and not scheduled: passive analysis engines, visual regression, journeys v2 and agent budgets, held-out benchmark suite, cross-browser, teams/RBAC with a worker queue and object storage. The sections below for M4 to M10 describe that backlog under its **old** numbers.

## Earlier order and rationale (before 2026-12-04)

| M | Name | Why here | Depends on |
|---|---|---|---|
| **M1** | Trustworthy execution | Every later category (perf, visual, security, resilience) produces failures that must be re-verified, classified and gated. Without it, adding categories adds false confirmed defects. | none |
| M2 | Egress-safe browser + CI surface | F3 blocks any multi-tenant release; CI needs API tokens and JUnit. | M1 (verdict, flaky) |
| M3 | Test management + vault | Auth testing and approval workflows need a real data model and encrypted secrets. | M2 (audit log) |
| M4 | Passive analysis engines | Cheap, deterministic, high-yield: performance, network, security headers/cookies, deeper a11y, responsive. | M1, M3 (budgets in project policy) |
| M5 | Visual regression | Needs baselines and artifacts storage. | M3 |
| M6 | Stateful journeys v2 and agent budgets | select/check/upload, auth restore, preconditions/cleanup, token budget, role-aware. | M3 |
| M7 | Benchmark suite v2 | Held-out apps, repeats, precision/recall/flake/cost, CI gate. Starts in parallel with M4. | M1 |
| M8 | Regression selection, schedules, integrations, retention, quotas | Needs history and tokens. | M2, M3, M7 |
| M9 | Cross-browser | Spike first (Playwright footprint vs disk budget). | M1 |
| M10 | Multi-tenant hardening | Teams/RBAC, queue and worker split, object storage. | M2, M8 |

---

## M1. Trustworthy execution (done 2026-12-03)

**Goal.** A failure is only called a confirmed defect after it reproduces. Infrastructure trouble, intermittent failures and timeouts are reported as such, and tests no longer contaminate each other.

**Design.**
1. *Isolation.* Before every test, clear cookies, `localStorage` and `sessionStorage` (adapter `reset_state()`), not only for journeys.
2. *Re-run policy.* A test that ends `failed` or `error` is re-run up to `FLAKE_RETRIES` (default 2) more times, each from a reset state, stopping at the first pass.
3. *Reproducibility* per execution: `reproducible` (every attempt failed at the same step), `intermittent` (a re-run passed), `inconclusive` (attempts failed differently), `infrastructure` (every attempt was an automation error). Passed and never-retried executions have none.
4. *Status.* New execution status `flaky` (failed once, passed on re-run). It is **not** a pass: it is counted separately and its failing attempt's evidence is kept. A failed attempt is never discarded.
5. *Bug classification and confidence.* Bugs get `classification` (`confirmed` | `suspected` | `flaky` | `needs_clarification` | `works_as_intended`) and a deterministic `confidence` (no LLM): reproduced on all of ≥3 attempts 0.95, on 2 attempts 0.85, not re-verified 0.5, inconclusive 0.4, intermittent 0.3. Re-detection can raise a classification (flaky < suspected < confirmed), never lower it. With `FLAKE_RETRIES=0` nothing is `confirmed`.
6. *Run verdict.* New job status `timed_out`. API exposes a derived `verdict`: `passed` | `failed` | `partially_failed` | `infrastructure_error` | `timed_out` | `cancelled`. A run counter `flaky` is added.
7. *Attempt log.* `test_executions.attempts` keeps `[{status, failed_step, error, duration_ms}]` for every attempt.

**DB.** `test_runs.flaky int`; `test_executions.attempts json`, `.reproducibility varchar(20) null`; `bugs.classification varchar(20)`, `.confidence float null`. Backfill: existing `needs_review` bugs → `needs_clarification`; all other existing bugs → `suspected` (they were never re-verified).

**API.** `RunOut` adds `flaky`, `verdict`; `ExecutionOut` adds `attempts`, `reproducibility`; `BugOut` adds `classification`, `confidence`; `ExecStatus`/`JobStatus` gain `flaky`/`timed_out`. All additive.

**Frontend.** Run detail: Flaky stat, verdict badge, filter, attempt history per result. Bug detail and list: classification and confidence badge. Types in `lib/api.ts`.

**Tests.** Unit: attempt classification table, confidence/classification mapping and rank-up, verdict function. Integration with a real browser: a page that fails only its first load → `flaky` and a flaky bug; a page that always fails → `reproducible`, `confirmed`, 3 attempts; cookie set by one test is invisible to the next (isolation). Benchmark `rules` re-run: must stay 13/14 found, 0 false findings, 0 duplicates, and no `flaky` on the benchmark site.

**Acceptance.** All 59 existing tests plus the new ones pass; benchmark numbers do not regress; `alembic check` clean; run detail and bug detail verified in a real browser; docs updated.

**Result (measured 2026-12-03).**
- `ruff` clean; **75 tests pass** (59 before + 16 new: 13 unit cases, 3 real-browser integration tests); `tsc` and `eslint` clean.
- The three integration tests failed before the change for the expected reasons (flaky page reported as `failed`; no `reproducibility` field; the second test saw the first test's cookie and cart: this reproduced finding F1).
- Migration `c4e6a8b0d2f3` tested on a throwaway SQLite database holding old rows: upgrade, backfill (old bugs → `suspected`, old questions → `needs_clarification`), `alembic check` clean, downgrade, upgrade. **Not yet applied to Supabase** (see IMPLEMENTATION_STATUS).
- Benchmark `rules` on the self-authored site: **13/14 found (D06 missed as before), 0 duplicates, 0 unmatched findings, 0 flaky, 0 errors** (38 passed, 17 failed, 2 questions of 57). Same as the documented pre-M1 result.
- **Cost:** run time 73 s versus about 50 s before, because each of the 17 failing tests now runs 3 times. Retry cost is not optimised (see below).
- UI verified in a real browser (private frontend + throwaway API + fixture site): run page (verdict badge, Flaky stat, filter, attempt history), bug detail (classification, confidence, evidence), bug list badges, no horizontal overflow at 390/768/1024 px. A pre-existing refetch race that dropped the last result from the list was found and fixed.

**Decisions and consequences to know about.**
- Flaky bugs are counted as open bugs (they are listed, with a `flaky` badge and 30 % confidence) and keep the severity the assertion gave them; there is no severity cap yet. CI gating by classification arrives with M2.
- `needs_review` outcomes are not re-run (they are already questions).
- Retries default to 2; set `FLAKE_RETRIES=0` to turn re-verification off (nothing is then `confirmed`).

**Out of scope (documented, not hidden).** `not_reproducible` for a previously failing bug whose test later passes N times (needs history, M8); retrying `needs_review` outcomes; retry cost optimisation when many tests fail for the same root cause.

---

## M2. Secure execution and CI/CD foundation (done 2026-12-03, with one documented gap)

**Delivered and verified.**
- **Egress control (fixes F3 for the browser process).** Per-session asyncio filtering proxy, no new runtime dependency; address policy judged on the connected IP; resolve once and connect to the checked IP; redirects re-judged per hop; WebSocket gate; connection, time and byte limits; Chrome flags with no other way out; fail closed. Verified with 128 unit/proxy tests (mocked DNS, controlled servers) and 10 real-Chrome tests against a hostile page. See [SECURE_BROWSER_NETWORKING.md](SECURE_BROWSER_NETWORKING.md).
- **API tokens.** `api_tokens` table (hash only), 9 scopes enforced per route from a fail-closed table, project binding, expiry, revocation, rotation with grace, throttling, never logged; token UI in Settings, verified in a real browser. See [API_TOKENS.md](API_TOKENS.md).
- **Exports.** `report.json` (versioned contract 1.0, JSON Schema, deterministic) and `report.junit.xml` (valid against Jenkins and Surefire schemas; flaky is not a clean pass; infrastructure errors are `<error>`; partial runs cannot look green). See [api/REPORT_SCHEMA.md](api/REPORT_SCHEMA.md).
- **CI.** `ci/testpilot.py` (stdlib only, exit codes 0/1/2/3/4/5/64, policies, no token leaks), GitHub composite action, example workflow, and a repository CI workflow (ruff, migration up/check/down/up, SSRF tests, all tests, frontend checks). See [CI_INTEGRATION.md](CI_INTEGRATION.md).
- **Structured audit events** for egress, tokens and exports (`testpilot.audit`), and **rate limiting** (failed token attempts per address, requests per token).

**Not delivered (explicit).**
1. **OS/container egress isolation (T2b).** Not delivered in M2. *Built in phase A (2026-12-04); still blocks multi-tenant release until verified on a deployment.*
2. **Audit log table.** Events go to the log stream; a persistent table moves to M10 with teams.
3. **Organisation-scoped tokens.** There is no organisation entity yet; "all my projects" tokens are the closest. Real org scope arrives with teams (M8/M10).
4. **Rate limiter is per process** (correct for one API instance); a shared store arrives with the M10 work queue.
5. The GitHub workflows were validated as YAML and by running the same CLI locally; they have **not been executed on GitHub's runners**.
6. Dependency audit (`pip-audit`, `npm audit`) in CI not yet added.

Acceptance, as achieved: hostile-site test passes (zero connections reach the forbidden listener, mutation-checked); a token for project A cannot read project B; JUnit validates against the Jenkins and Surefire schemas; CI exit codes verified against a real server and Chrome.

## Earlier M3. Test management and the vault (now phases B and C)

- Tables: `environments`, `auth_profiles` (+ encrypted `secrets`), `test_suites`, `test_case_versions`, `approvals`; `test_cases` gains `owner`, `tags`, `kind` (`automated`|`manual`), `approved_by`. Run config (browser, viewport, environment, suite) stored on the run.
- Secrets encrypted at rest with an app key (AES-GCM via `cryptography`, the only new dependency), referenced in steps as `{{secret:name}}`, resolved only inside the executor, **redacted** from logs, step results, screenshots' metadata, reports and LLM prompts. Redaction is tested by seeding a canary secret and grepping every output.
- Test Studio: edit steps, approve AI-generated tests, run one test or a suite.
- Role-aware scenarios (anonymous/user/admin) driven by auth profiles and agent-browser `state save/load`.

## M4. Passive analysis engines

Each is a deterministic engine that emits findings through the same classification and re-run pipeline.
- **Performance:** `vitals`/Performance API (FCP, LCP, CLS, TTFB, load, transfer size, long tasks); budgets in project policy; regression vs the previous run; findings labelled "lab measurement".
- **Network/API:** cross-origin failures, content-type mismatches, redirect chains, slow responses; user-defined API checks kept separate from browser-observed calls.
- **Security (passive only):** security headers, cookie flags, mixed content, HTTPS, form `action` over HTTP, secrets in JS, dangerous redirects. Separate "verified" from "suspected" findings. No payloads, no active scanning.
- **Accessibility+:** keyboard reachability, visible focus, dialog focus, heading order, form-error association; each rule tagged with its WCAG 2.2 criterion; a "needs manual assistive-technology review" list per page.
- **Responsive+:** seven viewport classes, clipped text, overlap, touch target size, unreachable controls.

## M5. Visual regression
Baselines per (page, viewport, browser) stored as artifacts; stabilisation (fonts ready, animations off via `set media reduced-motion`, scroll to load lazy content); masks and dynamic-content exclusions; pixel plus perceptual diff; side-by-side/overlay/difference review UI; approve-as-new-baseline flow.

## M6. Journeys v2 and agent budgets
`select`/`check`/`upload`/`download`/tab actions in the allowlist; preconditions, postconditions, cleanup and shared fixtures on tests; token and retry budgets; human-approval queue for destructive actions instead of outright refusal; natural-language business rules compiled to reviewable assertions.

## M7. Benchmark suite v2
Six more apps (e-commerce, SaaS dashboard, CMS, auth/permissions, complex forms, SPA, responsive), each with an independent ground-truth file, clean control pages, and **held-out** apps whose defects were planted by someone who has not read the rules. Scoring maps findings to defects by (page, kind) rather than by title text. Every app run ≥3 times; report recall, precision, false-positive and duplicate rates, reproducibility, flake rate, duration, tokens and cost; history in `docs/benchmarks/`; a CI job fails on regression.

## M8. Regression selection, schedules, integrations
Change-aware selection (page content hash diff, historical failures, priority); cron-style schedules; GitHub/GitLab/webhook integrations with HMAC-signed payloads; quotas and metering; retention for artifacts; policies (fail on critical, warn on regression, accepted known issues, baseline compare).

## M9. Cross-browser
Spike (≈2 days): can a Playwright-backed `BrowserSession` adapter reuse the existing interface and fit the disk budget? If yes, add Firefox and WebKit behind the same `Capability` model and a browser matrix that runs a smoke subset everywhere and the full suite on Chrome only. If no, verify agent-browser's Firefox and document WebKit as unsupported.

## M10. Multi-tenant hardening
Teams and roles, Postgres-backed work queue and a separate worker process (the `jobs.py` interface already isolates this), object storage for artifacts, per-tenant concurrency and storage quotas, execution isolation per tenant (one browser profile and one process group per run; containers when Docker is available).

## Dependencies introduced (with justification)
| Milestone | Dependency | Reason |
|---|---|---|
| B | `cryptography` | Authenticated encryption for secrets; hand-rolled crypto is not acceptable. |
| M5 | `Pillow` (or reuse agent-browser `diff screenshot`; decide in a spike) | Pixel and perceptual diff. |
| M9 | Playwright (only if the spike passes) | WebKit. |
