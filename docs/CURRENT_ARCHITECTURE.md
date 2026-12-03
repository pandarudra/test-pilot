# Current architecture (audit of 2026-12-03)

Audited at commit `558d17d` plus the uncommitted working tree (needs-review tier, journeys, benchmark). Everything below was read in source; "verified" means an automated test or the benchmark exercises it. The older [ARCHITECTURE.md](ARCHITECTURE.md) describes the MVP design intent; this file describes what the code does today and where it falls short of [PRODUCT_REQUIREMENTS.md](PRODUCT_REQUIREMENTS.md).

Baseline before any change in this effort: `ruff check` clean, **59 tests pass in 58.6 s** (unit, auth, pagination, 4 end-to-end with a real Chrome).

## 1. Shape of the system

```
Browser ──▶ Next.js 16 (better-auth session, email OTP)
              └─ /api/tp/[...path] gateway signs each call: x-testpilot-auth = ts.uid.HMAC (60 s)
                    ▼
            FastAPI (backend/app)  ── SQLAlchemy async ──▶ SQLite (dev) | Supabase Postgres
              ├─ api/        projects, runs, bugs, meta (routers; ownership via owned()/owned_project())
              ├─ jobs.py     in-process asyncio tasks; state persisted on the job row; SSE polls the row (1 s)
              ├─ explorer/   crawler (BFS, ≤15 pages, depth 2) + button/form probing + AI journey recorder
              ├─ planner/    rules.py (deterministic) · ai.py (LLM plan, validated) · service.py (persist)
              ├─ executor/   runner.py (one browser session per run) · assertions.py (21 actions)
              ├─ bugs/       detector.py: classify failed step → BugDraft → fingerprint → upsert
              ├─ ai/         llm.py (OpenAI-compatible client, retry/429) · analysis.py
              ├─ browser/    base.py (Capability, ENGINES) · adapters/agent_browser.py
              ├─ security/   url_guard.py (early URL check) · netpolicy.py (address policy) · egress_proxy.py (per-session filtering proxy)
              ├─ tokens.py · scopes.py · ratelimit.py · audit.py   API tokens, route→scope table, limiter, structured audit events
              └─ reports/    Jinja HTML (+ PDF by printing it with the same browser layer) · schema.py + export.py (JSON, JUnit)
         ci/testpilot.py   run, wait, download reports, exit code (stdlib only)
```

Size: backend `app/` ≈ 4.3 k lines; frontend ≈ 4.3 k lines TS/TSX (15 routes). Seven Alembic revisions (M1 added `c4e6a8b0d2f3`, M2 added `d5f7b9c1e3a4`).

## 2. Component inventory

| Component | What it does today | Verified by |
|---|---|---|
| Auth | Better-auth in Next; API trusts only the signed header; single owner per project; ids in URLs are random UUIDs; foreign ids return 404 | `test_auth.py` (9) |
| Egress security (M2) | `netpolicy` (address policy judged on the connected IP: v4/v6, mapped, NAT64, metadata, shared, reserved), per-session filtering `EgressProxy` (CONNECT and http; resolve once, connect to the checked IP; limits; WebSocket gate), Chrome flags that leave no other way out, fail-closed if the proxy dies. `url_guard.check_url` is the early, user-friendly check using the same policy. See [SECURE_BROWSER_NETWORKING.md](SECURE_BROWSER_NETWORKING.md) | `test_egress.py` (128), `test_egress_browser.py` (10, real Chrome) |
| API tokens (M2) | `api_tokens` table (hash only), scopes enforced per route from one table (`scopes.py`, fail closed), project binding, expiry, revocation, rotation, throttling; `current_user` accepts a signed header **or** `Authorization: Bearer`. See [API_TOKENS.md](API_TOKENS.md) | `test_tokens.py` (27) |
| Exports and CI (M2) | `reports/schema.py` (public JSON contract, version 1.0), `reports/export.py` (JSON + JUnit from one `Report`), `ci/testpilot.py` + GitHub composite action. See [api/REPORT_SCHEMA.md](api/REPORT_SCHEMA.md), [CI_INTEGRATION.md](CI_INTEGRATION.md) | `test_export.py` (30), `test_ci_cli.py` (20, real server + Chrome) |
| Explorer | Same-site BFS; skips files and destructive links; de-duplicates by content hash; clicks safe buttons; optional form submission (`EXPLORE_SUBMIT_FORMS`); inventories links, forms, buttons, inputs, nav; axe audit; screenshot per page | e2e + benchmark |
| Journey recorder | LLM chooses ≤3 goals and ≤6 steps per journey, one validated step at a time; saved as a deterministic test; LLM may only flag text literally on the page, and only as a question | unit (3) + benchmark `ai` mode |
| Planner (rules) | Per page: health, link, form (empty submit, invalid email, maxlength, valid submit), button (effect oracle), responsive (375/768), a11y | e2e + benchmark |
| Planner (AI) | LLM proposes tests; every one is re-validated against `TestStep` and the inventory; rejected otherwise | unit with mocked endpoint; live only in benchmark |
| Schema | `TestStep.action` is a 21-value allowlist; `extra="forbid"`; a test needs ≥1 assertion | `test_unit.py` |
| Executor | One browser session per run, tests run sequentially; each step re-validated; capability check → `skipped`; evidence (final URL, console, failed same-site requests, screenshot) always collected | e2e |
| Verification | 14 assertions incl. effect-observation (URL/DOM/fields/storage/network fingerprint), success-message oracle, broken-text scan, overflow, field validity, axe | e2e + benchmark |
| Bug engine | `classify()` maps the failed assertion to a draft; fingerprint = sha256(signature); same signature → same bug (`occurrences`++, reopen if resolved); `needs_review` tier for unprovable cases | `test_unit.py` (5) + benchmark |
| Jobs | `asyncio.create_task` per job, global semaphore (default 2), 900 s timeout, cancel, mark-interrupted on boot | e2e (cancel) |
| Reports | Self-contained HTML with inlined screenshots; PDF via Chrome print | e2e |
| Benchmark | 7-page buggy shop, 14 planted defects, clean control page; `drive.py rules\|ai`, scored by `manifest.py` | self |

## 3. Findings

Severity: **S** = security, **R** = reliability/trust, **C** = coverage, **M** = maintainability. File references are to the audited tree.

| # | Sev | Finding | Evidence | Consequence |
|---|---|---|---|---|
| F1 | R | **Tests are not isolated from each other.** One browser session serves the whole run; only `source == "journey"` clears local/session storage, and cookies are never cleared. | `executor/runner.py:126-127` | A login cookie or stored cart from one test changes later results. Failures can be order-dependent. |
| F2 | R | **No flake handling.** A failed test becomes a bug immediately; there is no re-run, so timing noise on a real site is filed as a defect. | `runner.py:231-233` | The "never file a false confirmed defect" gate cannot be met on real sites. |
| F3 | S | **The redirect/navigation guard runs after the request.** `guard_location` checks the URL once the page has already loaded; only the *target host* is pinned. Subresources, XHR/fetch from the page, IP-literal URLs and cross-origin redirects are unrestricted. | `runner.py:75-84`, `security/url_guard.py:1-10` (the module admits it) | A hostile site under test can make the TestPilot host's browser call internal services or the cloud metadata IP. Blocks the SaaS release. |
| F4 | R | **Timeouts and infrastructure failures look like app failures at run level.** `JobStatus` has no `timed_out`/infrastructure value; a timeout is stored as `failed`. | `jobs.py:68-74`, `models.py:33-38` | A CI gate cannot tell "the site is broken" from "our worker died". |
| F5 | R | **Jobs are in-process.** A restart marks every in-flight job failed; results already saved per test survive, but the run cannot resume. One run per project; global concurrency 2. | `jobs.py:95-104`, `api/runs.py:29-35` | No horizontal scale; no resumable reports. Acceptable for MVP. |
| F6 | S | **No place for credentials.** Fill values are stored as plaintext JSON in `test_cases.steps`; the planner embeds a sample password; the journey recorder refuses anything needing an account. | `models.py:203`, `planner/rules.py:27` | Authenticated testing (a core requirement) cannot be built safely until there is an encrypted vault and `{{secret}}` placeholders. |
| F7 | R | **Findings carry no confidence or classification.** A hard assertion failure, a heuristic and an AI guess differ only by `status` (`open` vs `needs_review`). | `bugs/detector.py`, `models.py:264-298` | The directive's confirmed / suspected / flaky / infrastructure / not-reproducible taxonomy cannot be expressed. |
| F8 | M | **Benchmark scoring is partly circular.** `manifest.py` matches the exact title strings `classify()` produces, and `GROUND_TRUTH.md` says the site was written after the rule planner. One site, one run per mode. | `tests/bench/manifest.py`, `GROUND_TRUTH.md` | 14/14 is a regression guard, not a recall estimate. Held-out apps are required before any recall claim. |
| F9 | C | **Browser throughput.** Every browser command is an `agent-browser` subprocess (`--json`). Measured ≈0.7 s per check in the efficiency report. | `adapters/agent_browser.py:54-99` | Fine for hundreds of checks per run; a ceiling for visual/perf matrices. A persistent CDP connection is the upgrade path. |
| F10 | C | **Capability model lacks** `network_mock`, `storage`, `tabs`, `download/upload`, `trace`, `video`, `vitals`. agent-browser 0.45 already provides all of them (`network route`, `set offline`, `cookies`, `storage`, `tab`, `upload`, `download`, `trace`, `record`, `vitals`, `state save/load`). | `browser/base.py:9-19`, `agent-browser --help` | Most missing test categories need adapter work, **not a new browser framework**. |
| F11 | C | **Chrome only.** Firefox is declared but unverified and lacks axe (CDP); no WebKit. | `browser/base.py:50-55` | Cross-browser is the one requirement where Playwright is justified. See §5. |
| F12 | S | **No programmatic API access, rate limiting, audit log, quotas or teams.** Auth exists only as the Next gateway's signed header. | `auth.py`, `main.py` | CI/CD integration and multi-tenant SaaS need API tokens, per-tenant limits and an audit trail. |
| F13 | M | **JSON columns for steps, results and evidence.** Fine for whole-row reads; blocks querying by step, assertion or evidence kind. | `models.py` (ponytail note) | Reporting across assertions (e.g. pass rate per category) must be derived from rows, not queried. |
| F14 | M | **Repo hygiene:** `.agents/skills/design-taste-frontend` (hundreds of vendored asset files) is tracked by git. | `git ls-files` | Unrelated to the product; inflates clones. Not touched here. |
| F15 | C | **Dashboard counts are real** (queried from rows), but there is no time series: no trends, flaky list, coverage or duration metrics. | `api/meta.py` | Several required dashboard panels have no data source yet. |

**Status after M1 (2026-12-03):** F1 (isolation), F2 (re-run), F4 (timed-out status and run verdict) and F7 (classification, confidence) are fixed and tested. F3, F5, F6, F8–F15 are unchanged. F4 remains partly open: the `timed_out` job path has no test. See [TECHNICAL_ROADMAP.md](TECHNICAL_ROADMAP.md).

**Status after M2 (2026-12-03):** F3 (SSRF via the page under test) is **closed for the browser process** and verified end to end in a real browser against a hostile page; the remaining gap is OS/container-level egress isolation (T2b), which is documented, not built, and still **blocks a multi-tenant release**. F12 is partly fixed: API tokens, scopes, rate limiting and structured audit events exist; teams, quotas and a persistent audit table do not (M8, M10). CI/CD integration (JUnit, JSON, exit codes, GitHub Action) exists and is verified locally; the workflow has not been run on GitHub's runners.

## 4. What is solid and must be preserved

- The **AI-plans / engine-verifies** split is already enforced: `TestStep` allowlist, step re-validation at execution, AI output validated against the inventory, prompt fencing of scraped text, AI "anomalies" demoted to questions.
- The **needs-review tier** (a click with no observable effect is a question, not a bug) is the right model for "uncertain findings are classified separately".
- **Ownership and URL hygiene** (404 for foreign ids, UUID public ids, signed gateway header, fail-closed boot without the secret).
- **Per-test persistence** during a run (partial results survive a crash).
- The **AI client** (timeouts, 429 back-off, retired-model hint, provider-independent) and its `LLMError` boundary.
- **Root-cause de-duplication** by signature.

## 5. Decision: keep agent-browser, do not adopt Playwright now

The brief says to keep the existing automation framework unless the audit shows a concrete limitation.

- Network mocking and abort, offline mode, cookies, storage, uploads, downloads, tabs, traces, video, HAR, vitals and saved auth state are all in agent-browser 0.45 (F10): **no limitation**, just unwired capabilities.
- The only concrete limitation is **WebKit** (and a verified Firefox). That is a single requirement (REQ-XB-1) and is deferred to milestone M9, gated on a spike that measures Playwright's footprint against this machine's disk budget (about 11 GB free at audit time, 98 % used) and whether an adapter behind the existing `BrowserSession` interface is enough.
- Rewriting the adapter now would add risk and a ~1 GB browser download for zero new coverage.

## 6. Data model today

`projects` → `explorations` → `discovered_pages`; `projects` → `test_cases`; `projects` → `test_runs` → `test_executions` (→ `bugs`). Missing relative to the target model: environments, auth profiles/secrets, suites and test versions, approvals, run configuration (browser, viewport, environment), artifacts, visual baselines, performance samples, API tokens, webhooks, schedules, audit log, usage meter. Planned additions per milestone are in [TECHNICAL_ROADMAP.md](TECHNICAL_ROADMAP.md).
